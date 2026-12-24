"""
One turn of the conversation: what was said, in; a reply as data, out.

    sentence → understand (a command) or reading (a question) → plans / answers

This file only decides which of those a sentence is, and keeps what the next
one may refer back to. It is the seam for a language model: something that
reads freer sentences would replace the reading and still hand over the same
operations and the same list query. What may be seen, what may be done, the
rehearsal and the confirmation would not change, because none of them trusts
the reader.

A reply:

    {"text": …, "steps": [how it was read], "unused": [words not used],
     "blocks": [see answers.py, plus "plan" and "choices"], "suggestions": [sentences to say next]}
"""
import re

from data import query
from foundation import words
from schema.engine import display_label

from . import answers, language, understand
from .answers import capital, lower
from .lexicon import Lexicon, field_forms, short_forms
from .models import Plan
from .plans import Stopped, confirm, propose, say_step, undo
from .reading import MOST, ranking, read, recall
from .understand import Ask, Focus, Stop

YES = r"(?:yes|yep|yeah|yup|ok(?:ay)?|sure|confirm(?:ed)?|do (?:it|that)|go ahead|proceed|looks good|haan|ji|theek hai)(?:[ ,]+(?:please|do it|go ahead|confirm))?"
NO = r"(?:no|nope|cancel|stop|don't|dont|do not|never ?mind|dismiss|not now|forget it|nahi)(?:[ ,]+(?:thanks|thank you|cancel(?: it)?|do it))?"
UNDO = r'(?:undo|revert|reverse|put)(?: (?:it|that|this|the last (?:one|change)))?(?: back)?'
HELP = r"(?:help|what (?:can|do) you do|what can (?:command|i (?:do|ask|say))(?: do| here)?|show (?:me )?what (?:command|you) can do|how does (?:this|command) work|commands|\?)"
HELLO = r'(?:hi|hello|hey|salam|assalam[ -]?o[ -]?alaikum|aoa|good (?:morning|afternoon|evening))(?: there| command| clicker)?'
THANKS = r'(?:thanks?|thank you|thx|shukriya|great|perfect|nice|cool)(?: a lot| so much| you)?'
ATTENTION = (
    r"\b(?:needs? (?:my )?attention|waiting (?:for|on) me|on my plate|my (?:to-?dos?|tasks|day|work)|catch me up|brief me|morning brief|"
    r"what(?:'s| is)? (?:should i|do i need to|to) do|what(?:'s| is) (?:new|up|next|urgent|going on)$|where (?:do|should) i start|what needs)\b"
)
HISTORY = r"\b(?:what happened (?:to|with|on)|history (?:of|for|on)|who (?:changed|touched|edited|approved|posted|created|made)|activity (?:on|of|for)|changes? (?:to|on)|timeline (?:of|for))\b"
OPEN = r'^(?:open|go to|take me to|jump to|bring up|pull up)\s+(?:the\s+)?'
NEXT = r"\b(?:what(?:'s| is) next|next step|blocking|blocked|holding|stuck|waiting (?:for|on)|who has to|what happens next)\b"
ABOUT_THEM = r"^(?:and|only|just|but|now|what about|how about|of (?:those|these|them)|which (?:of|ones?)|the ones|those|these|them)\b"
FOLLOW = (
    r"^(?:and|only|just|but|now|what about|how about|of (?:those|these|them)|which (?:of|ones?)|the ones|those|these|them|that|over|under|above|below|between|"
    r"more than|less than|by|per|sort|order|group|split|break|compare|versus|vs|without|with|except|excluding|not|in|for|from|since|before|after|last|this|"
    r"today|yesterday|show (?:me )?(?:them|those|only|just|the ones)|list (?:them|those)|how many|how much|total|average|sum|biggest|largest|smallest|latest|oldest|top)\b"
)
QUESTION = r"^(?:what|who|which|when|where|why|how|show|list|find|is|are|do|does|did|any|count|total)\b"


def reply(user, conversation, sentence, context, ip_address):
    """Answer one sentence, and leave the conversation's memory ready for the next."""
    return _Turn(user, conversation, context, ip_address).answer(sentence)


def declared_views(thing):
    """The views a module gives its list, less any that lean on a field this person can't read."""
    views = []
    for declared in query.declared_views(thing.model):
        state, dropped = query.narrow_view(declared, thing.fields)
        if not dropped:
            views.append({**state, 'label': words.reword(thing.model, declared['label'])})
    return views


def _body(text, *blocks, steps=(), unused=(), suggestions=()):
    return {'text': text, 'steps': list(steps), 'unused': list(unused), 'blocks': [b for b in blocks if b], 'suggestions': list(dict.fromkeys(suggestions))[:4]}


def _choices(choices):
    return {'type': 'choices', 'choices': [{'label': c['label'], 'say': c['say']} for c in choices]} if choices else None


class _Turn:
    def __init__(self, user, conversation, context, ip_address):
        self.lexicon = Lexicon(user)
        self.conversation = conversation
        self.memory = conversation.memory
        self.ip_address = ip_address
        self.page = self._page(context)
        # Opening another record changes the subject: "it" is now that one, not the last one talked about.
        if self.page and self.page[1] and list(self.page) != self.memory.get('page'):
            self.memory['page'] = list(self.page)
            self.memory.pop('record', None)

    def _page(self, context):
        """The kind of record (and the record) the person has open, if they may see it."""
        if not isinstance(context, dict):
            return None
        thing = self.lexicon.thing(f'{context.get("app_label")}.{context.get("model")}')
        if thing is None:
            return None
        pk = context.get('id')
        visible = isinstance(pk, int) and not isinstance(pk, bool) and thing.records().filter(pk=pk).exists()
        return thing.key, pk if visible else None

    @property
    def focus(self):
        record = self.memory.get('record')
        return Focus(record=tuple(record) if record else None, reading=recall(self.lexicon, self.memory.get('list')), page=self.page)

    def _remember(self, thing, pk):
        self.memory['record'] = [thing.key, pk]

    # ----------------------------------------------------------- the order things are tried in

    def answer(self, said):
        said = language.tidy(said)
        bare = said.rstrip(' .!?').lower() or said
        pending = self.memory.pop('pending', None)
        plan = self.conversation.plans.filter(status=Plan.PROPOSED).last()
        if plan and re.fullmatch(YES, bare):
            return settle(self.lexicon, plan, 'confirm', self.ip_address)[1]
        if re.fullmatch(NO, bare):
            if plan:
                return settle(self.lexicon, plan, 'dismiss', self.ip_address)[1]
            return _body('Okay, leaving that.' if pending else 'There is nothing to cancel.')
        if re.fullmatch(UNDO, bare):
            return self._undo()
        if re.fullmatch(YES, bare):
            if pending:
                self.memory['pending'] = pending
                return _body(f'I still need the {lower(self.lexicon.thing(pending["operations"][pending["index"]]["thing"]).fields[pending["field"]]["label"])} first.')
            return _body('There is nothing waiting for your go-ahead.')
        if re.fullmatch(HELP, bare):
            return help_reply(self.lexicon)
        if re.fullmatch(HELLO, bare):
            return _body('Hello. Ask me about your records, or tell me what to do with them.', suggestions=starters(self.lexicon))
        if re.fullmatch(THANKS, bare):
            return _body('Any time.')

        sentence, changed = self.lexicon.corrected(said)
        spelling = [f'Read “{a}” as “{b}”' for a, b in changed]
        try:
            if pending and not re.match(QUESTION, bare) and not self._is_new_command(sentence):
                body = self._fill(pending, said)
            else:
                body = self._route(sentence)
        except Ask as ask:
            if ask.pending:
                self.memory['pending'] = ask.pending
            body = _body(ask.text, _choices(ask.choices))
        except Stop as stop:
            body = _body(stop.text, suggestions=stop.suggestions)
        body['steps'] = [*spelling, *body['steps']]
        return body

    def _is_new_command(self, sentence):
        return understand._starts_with_verb(self.lexicon, sentence)

    def _route(self, sentence):
        if re.search(ATTENTION, sentence, re.IGNORECASE) and not self._names_a_record(sentence):
            text, blocks = answers.attention(self.lexicon)
            return _body(text, *blocks)
        opening = re.match(OPEN, sentence, re.IGNORECASE)
        if re.search(HISTORY, sentence, re.IGNORECASE):
            return self._history(sentence)
        if opening:
            opened = self._open(sentence[opening.end():])
            if opened:
                return opened
        if not re.match(QUESTION, sentence, re.IGNORECASE):
            command = understand.command(self.lexicon, sentence, self.focus)
            if command:
                return self._propose(command.operations)
        about = self._about_one(sentence)
        if about:
            return about
        named = answers.summary_named(self.lexicon, sentence)
        if named:
            thing, summary = named
            text, blocks = answers.summary_answer(thing, summary)
            self.memory['list'] = read(self.lexicon, thing.plural).keep() | {'filters': summary['filter'], 'said': [summary['label']]}
            return _body(text, *blocks, suggestions=['List them'])
        return self._question(sentence) or self._unknown(sentence)

    # ------------------------------------------------------------------ doing

    def _propose(self, operations):
        gap = understand.missing(self.lexicon, operations)
        if gap:
            index, thing, name = gap
            text, choices = understand.question(self.lexicon, thing, name)
            raise Ask(text, choices, {'operations': operations, 'index': index, 'field': name})
        try:
            plan = propose(self.lexicon, self.conversation, operations)
        except Stopped as stopped:
            return self._stopped(operations, stopped)
        mains = [e for e in plan.shown['effects'] if e.get('main')]
        count = len({(str(e['model']), e['id'], e['display']) for e in mains})
        left = sum(g['count'] for g in plan.shown['left_out'])
        text = 'Here is exactly what will change. Nothing has happened yet.'
        if left:
            text = f'I can do this for {count} of {count + left}. The rest are listed with the reason. Nothing has happened yet.'
        if len(plan.operations) == 1 and isinstance(plan.operations[0].get('id'), int):
            self.memory['record'] = [plan.operations[0]['thing'], plan.operations[0]['id']]
        return _body(text, {'type': 'plan', 'id': plan.pk})

    def _stopped(self, operations, stopped):
        """A rule refused. Ask for the value it wants, or say why and what is possible instead."""
        operation = operations[stopped.index]
        thing = self.lexicon.thing(operation['thing'])
        # The refusal may be about a record made earlier in the chain ("post it" needs the payment's reference).
        index = int(operation['id'][1:]) if isinstance(operation.get('id'), str) else stopped.index
        maker = operations[index]
        for name, problem in stopped.fields.items():
            if maker['do'] == 'create' and maker['thing'] == operation['thing'] and name in thing.writable(creating=True):
                raise Ask(f'{thing.fields[name]["label"]}: {problem}', pending={'operations': operations, 'index': index, 'field': name})
        text, suggestions = stopped.reason, []
        if operation['do'] == 'transition' and isinstance(operation['id'], int):
            obj = thing.records().filter(pk=operation['id']).first()
            if obj is not None:
                handle = thing.handle(obj)
                self._remember(thing, obj.pk)
                states = {s['value']: s['label'] for s in thing.states()}
                if stopped.index:
                    reached = states[thing.workflow['transitions'][operations[stopped.index - 1]['steps'][0]]['to']]
                    text = f'I can take it as far as {reached}, but not further. {text}'
                    suggestions = [f'Move {handle} to {reached}']
                else:
                    target = states[thing.workflow['transitions'][operation['steps'][0]]['to']]
                    try:
                        if len(understand._walk(understand.Targets(thing, [obj.pk], False, handle), thing.workflow['transitions'][operation['steps'][0]]['to'])) > 1:
                            suggestions = [f'Move {handle} to {target}']
                    except Stop:
                        pass
                suggestions += [say_step(thing, label, handle) for label, _ in understand.next_steps(thing, obj)]
        return _body(text, suggestions=suggestions)

    def _fill(self, pending, said):
        """The answer to a question Command asked: put it in, and carry on."""
        operations = pending['operations']
        operation = operations[pending['index']]
        thing = self.lexicon.thing(operation['thing'])
        if thing is None or pending['field'] not in thing.writable(creating=True):
            raise Stop('That isn’t something you can add any more.')
        # "2 lakh and post it": the value, and what to do after.
        onward = re.search(r'\s*,?\s+(?:and then|and|then)\s+', said)
        rest = said[onward.end():] if onward and self._is_new_command(said[onward.end():]) else None
        said = said[: onward.start()] if rest else said
        try:
            value = understand.value_of(self.lexicon, thing, pending['field'], re.sub(r'^(?:it is|it\'s|for|to|from|on|by)\s+', '', said, flags=re.IGNORECASE))
        except Ask as ask:
            ask.pending = pending
            raise
        except Stop as stop:
            text, choices = understand.question(self.lexicon, thing, pending['field'])
            raise Ask(f'{stop.text} {text}', choices, pending) from stop
        operation['values'][pending['field']] = value
        if rest:
            more = understand.command(self.lexicon, rest, Focus(record=(operation['thing'], f'${pending["index"]}'), page=self.page))
            operations = [*operations, *more.operations]
        return self._propose(operations)

    def _undo(self):
        plan = self.conversation.plans.filter(status__in=[Plan.DONE, Plan.UNDONE]).last()
        if plan is None or plan.status == Plan.UNDONE:
            return _body('There is nothing here to undo.')
        return settle(self.lexicon, plan, 'undo', self.ip_address)[1]

    # ------------------------------------------------------------- one record

    def _find_one(self, sentence, *, loose=False):
        """The single record a sentence names, by number, by "it", or (loose) by name: (thing, obj, what is left)."""
        text = language.Text(sentence)
        for thing in self.lexicon.things:
            found, missing = thing.by_number(text)
            if found:
                return (thing, found[0], text) if len(found) == 1 else None
            if missing:
                raise Stop(f'I couldn’t find {missing[0]}.')
        if text.find(understand.IT):
            named = self.lexicon.named(text)
            for spot in (self.focus.record, self.page):
                thing = self.lexicon.thing(spot[0]) if spot and spot[1] else None
                if thing and named in (None, thing):
                    text.take(understand.IT)
                    obj = thing.records().filter(pk=spot[1]).first()
                    if obj:
                        return thing, obj, text
        if loose:
            named = self.lexicon.named(text)
            for name in named.names if named else ():
                text.take_phrase(name)
            phrase = ' '.join(text.leftover())
            found = self.lexicon.records_by_name(phrase, [named] if named else None) if phrase else []
            if len(found) == 1:
                text.take_phrase(phrase)
                return (*found[0], text)
            if found:
                raise Ask(f'Which “{phrase}”?', [{'label': display_label(o), 'say': sentence.replace(phrase, t.handle(o))} for t, o in found[:6]])
        return None

    def _names_a_record(self, sentence):
        text = language.Text(sentence)
        return any(any(thing.by_number(text)) for thing in self.lexicon.things) or (
            bool(text.find(r'\b(?:it|this)\b')) and bool(self.focus.record or (self.page and self.page[1])))

    def _history(self, sentence):
        found = self._find_one(re.sub(HISTORY, ' ', sentence, count=1, flags=re.IGNORECASE), loose=True)
        if not found:
            raise Stop('Whose history? Name one record, by its number or its name.')
        thing, obj, _ = found
        self._remember(thing, obj.pk)
        block = answers.history(thing, obj)
        who = re.search(r'\bwho (changed|touched|edited|approved|posted|created|made)\b', sentence, re.IGNORECASE)
        text = f'Everything that has happened to {display_label(obj)}, newest first.'
        if who and block['entries']:
            verb = who.group(1).lower()
            fits = [e for e in block['entries'] if (e['action'] == 'create' if verb in ('created', 'made') else True)]
            if verb in ('approved', 'posted'):
                fits = [e for e in fits if any(str(c.get('after') or '').lower().startswith(verb[:5]) for c in e['changes'])]
            if fits:
                text = f'{fits[0]["who"]}, most recently.' if verb not in ('created', 'made') else f'{fits[0]["who"]} did.'
            else:
                text = f'Nobody has yet. Here is what has happened to {display_label(obj)}.'
        return _body(text, block)

    def _open(self, rest):
        found = self._find_one(rest, loose=True) if not self.lexicon.named(language.Text(rest)) or re.search(r'\d', rest) else None
        if found:
            return self._card(found[0], found[1])
        return None

    def _card(self, thing, obj, lead=None):
        _, block = answers.record(thing, obj)
        self._remember(thing, obj.pk)
        steps = understand.next_steps(thing, obj)
        # The card names the record and its state, so the sentence only says what was asked and what comes next.
        text = ' '.join(filter(None, [lead, answers.next_for(thing, obj, steps) if thing.workflow else ''])) or f'Here is the {thing.singular}.'
        handle = thing.handle(obj)
        return _body(text, block, suggestions=[*[say_step(thing, label, handle) for label, _ in steps[:2]], f'What happened to {handle}?'])

    def _about_one(self, sentence):
        """A question about one record: "what's the fee on JOB-7", "what is blocking it", or just "JOB-7"."""
        text = language.Text(sentence)
        found = self._find_one(sentence)
        if not found:
            return None
        thing, obj, text = found
        for name in thing.names:
            text.take_phrase(name)
        # Another kind of record is named: "disbursements on JOB-7" is a list.
        if self.lexicon.named(text) and not any(text.has(form) for n, f in thing.fields.items() for form in field_forms(n, f)):
            return None
        if re.search(NEXT, sentence, re.IGNORECASE):
            return self._card(thing, obj)
        forms = sorted([(form, n) for n, f in thing.fields.items() for form in field_forms(n, f)] + list(short_forms(thing.fields).items()), key=lambda p: -len(p[0]))
        for form, name in forms:
            if thing.fields[name]['type'] not in ('one_to_many', 'many_to_many') and text.take_phrase(form):
                envelope, _ = answers.record(thing, obj)
                value = answers.said_value(thing.fields[name], answers.cell(thing, envelope, name))
                label = thing.fields[name]['label']
                lead = f'{label} is {value}.' if value else f'{label} isn’t set.'
                return self._card(thing, obj, lead)
        left = text.leftover()
        body = self._card(thing, obj)
        if left:
            body['text'] = f'I couldn’t find “{left[0]}” on it. {body["text"]}'
            body['unused'] = left
        return body

    # -------------------------------------------------------------- questions

    def _question(self, sentence):
        kept = self.focus.reading
        text = language.Text(sentence)
        named = self.lexicon.named(text)
        follows = bool(re.match(FOLLOW, sentence, re.IGNORECASE))
        view = self._view(sentence)
        if view:
            return self._answer_reading(view)
        ranked = ranking(self.lexicon, sentence)
        if ranked:
            return self._answer_reading(ranked)
        base = kept if kept and (named is kept.thing and re.match(ABOUT_THEM, sentence, re.IGNORECASE) or named is None and follows or named is None and self.lexicon.implied(text) in (None, kept.thing)) else None
        thing = None
        if named is None and base is None:
            thing = self.lexicon.implied(text)
            if thing is None and follows and self.page:
                thing = self.lexicon.thing(self.page[0])  # "only the overdue ones", said on a list
        if named is None and not follows:
            only_a_name = self._by_name(sentence)
            if only_a_name:
                return only_a_name
        if kept:
            kept.limit = kept.ordering = None
        measured = named is None and re.search(r'\b(?:average|total|sum|how much|biggest|largest|highest|smallest|lowest)\b', sentence, re.IGNORECASE)
        if measured:
            # "average service fee" names a kind of record by the amount only it has.
            owners = [t for t in self.lexicon.things if t.nav and any(
                text.has(form) for n, f in t.fields.items() if f['type'] in query.NUMBER_TYPES for form in field_forms(n, f))]
            if owners and (base is None or base.thing not in owners):
                thing, base = owners[0], None
        before = kept.keep() if kept else None
        reading = read(self.lexicon, sentence, thing=thing, base=base) if thing or base or named else None
        if reading is None:
            return self._by_name(sentence)
        if base is not None and reading.leftover and not re.match(ABOUT_THEM, sentence, re.IGNORECASE):
            return self._by_name(sentence)  # words the last list has no place for: a new question, not a follow-up
        if base is not None:
            if not re.search(r'\b(?:how many|how much|total|average|sum|count)\b', sentence, re.IGNORECASE) and re.search(r'\b(?:show|list|which|ones|only|them)\b', sentence, re.IGNORECASE):
                reading.measure = 'list'
            if reading.keep() == before and not re.search(understand.THEM, sentence, re.IGNORECASE) and not (reading.group_by or reading.ordering or reading.compare):
                # Nothing in it narrowed the last list: it wasn't a follow-up after all.
                return self._by_name(sentence)
        elif reading.leftover and named is None and not reading.filters:
            return self._by_name(sentence)
        return self._answer_reading(reading)

    def _view(self, sentence):
        """A list's own named view: "free days running out", "bills overdue over 90 days"."""
        text = language.Text(sentence)
        named = self.lexicon.named(text)
        for thing in [named] if named else self.lexicon.things:
            for view in declared_views(thing):
                trial = language.Text(sentence)
                if len(view['label'].split()) < 2 or not trial.take_phrase(view['label']):
                    continue
                for name in thing.names:
                    trial.take_phrase(name)
                if trial.leftover():
                    continue
                reading = read(self.lexicon, thing.plural)
                reading.filters, reading.said = list(view.get('filters') or []), [view['label']]
                reading.ordering, reading.group_by = view.get('ordering'), None
                if view.get('group_by') in thing.fields and ' by ' in f' {view["label"].lower()} ':
                    reading.group_by, reading.said = view['group_by'], []  # "jobs by stage" is asking for the split itself
                return reading
        return None

    def _answer_reading(self, reading):
        thing = reading.thing
        text, blocks = answers.answer(self.lexicon, reading)
        if reading.leftover:
            unread = ' and '.join(f'“{w}”' for w in reading.leftover[:3])
            text = f'I couldn’t match {unread}, so this leaves {"it" if len(reading.leftover) == 1 else "them"} out. {text}'
        self.memory['list'] = reading.keep()
        rows = next((b['rows'] for b in blocks if b['type'] == 'records'), [])
        if len(rows) == 1:
            self._remember(thing, rows[0]['id'])
        steps = [capital(thing.plural), *reading.said]
        if reading.group_by:
            steps.append(f'Grouped by {lower(thing.fields[reading.group_by]["label"])}')
        if reading.ordering:
            by = thing.fields[reading.ordering.lstrip('-')]
            ends = ('Latest', 'Earliest') if by['type'] in ('date', 'datetime') else ('Highest', 'Lowest')
            steps.append(f'{ends[0] if reading.ordering.startswith("-") else ends[1]} {lower(by["label"])} first')
        return _body(text, *blocks, steps=steps, unused=reading.leftover, suggestions=self._follow_ups(reading, rows) if blocks else [f'Show all {thing.plural}'])

    def _follow_ups(self, reading, rows):
        """What a person would reasonably say next, each of which works."""
        thing, suggestions = reading.thing, []
        if rows and not reading.leftover:
            waiting = {}
            looked = thing.records().filter(pk__in=[r['id'] for r in rows]) if reading.limit else reading.rows()[:30]
            for obj in looked:
                for label, _ in understand.next_steps(thing, obj):
                    waiting[label] = waiting.get(label, 0) + 1
            if waiting:
                label = max(waiting, key=waiting.get)
                if label.lower() in thing.steps:
                    suggestions.append(say_step(thing, label, 'them' if len(rows) > 1 else 'it'))
        used = {raw.split(':')[0] for raw in reading.filters}
        groupable = [n for n in thing.schema['list'].get('groupable', []) if n != reading.group_by and n not in used and 'computed' not in thing.fields[n]]
        state = (thing.schema.get('workflow') or {}).get('field')
        for name in sorted(groupable, key=lambda n: n != state)[:1]:
            f = thing.fields[name]
            suggestions.append(f'Split them by {"month" if f["type"] == "date" else lower(f["label"])}')
        amount = answers.money_field(thing)
        if reading.measure == 'list' and amount and not reading.limit:
            suggestions.append(f'The biggest 3 by {lower(thing.fields[amount]["label"])}')
        elif reading.measure in ('sum', 'count') and not reading.compare and answers.date_field(thing):
            suggestions.append('Compare with last month')
        if reading.group_by or reading.measure != 'list':
            suggestions.append('List them')
        return suggestions

    def _by_name(self, sentence):
        """Only a name was said: "Makran", "who is Rashid"."""
        if re.search(rf'\b(?:{MOST})\b', sentence):
            return None
        phrase = ' '.join(language.Text(sentence).leftover())
        if not phrase or len(phrase.split()) > 6:
            return None
        found = self.lexicon.records_by_name(phrase)
        if len(found) == 1:
            return self._card(*found[0])
        if found:
            return _body(f'Several records match “{phrase}”.', _choices([
                {'label': f'{display_label(o)}', 'say': f'Open {t.singular} {t.handle(o)}' if not re.search(r'\d', t.handle(o)) else f'Open {t.handle(o)}'} for t, o in found[:6]
            ]))
        return None

    def _unknown(self, sentence):
        """Said plainly, with ways of asking that work, never a guess."""
        kinds = [t.plural for t in self.lexicon.things if t.nav][:4]
        if not kinds:
            return _body('Your role doesn’t open any records yet, so there is nothing I can answer. Ask an Owner or Manager to give you access.')
        listed = f'{", ".join(kinds[:-1])} or {kinds[-1]}' if len(kinds) > 1 else kinds[0]
        return _body(f'I didn’t follow that. I work with your own records, so name what you mean: {listed}.', suggestions=starters(self.lexicon))


# ------------------------------------------------------- settling a plan


def settle(lexicon, plan, do, ip_address):
    """
    The person's answer to a plan: (the plan, what Command says next). Shared by the card's buttons and by
    saying "yes", "cancel" or "undo". The caller holds the plan's row lock when buttons are pressed.
    """
    title = plan.shown['title']
    if do == 'dismiss':
        plan.status = Plan.DISMISSED
        plan.save(update_fields=['status'])
        return plan, _body('Left as it was. Nothing changed.')
    if do == 'undo':
        try:
            undo(lexicon, plan, ip_address)
        except Stopped as stopped:
            return plan, _body(stopped.reason)
        return plan, _body('Undone. Everything is back as it was, and both changes are on the activity trail.')
    try:
        done = confirm(lexicon, plan, ip_address)
    except Stopped as stopped:
        plan.status = Plan.REPLACED
        plan.save(update_fields=['status'])
        return plan, _body(f'I stopped, and nothing was changed. {stopped.reason}')
    if not done:
        try:
            fresh = propose(lexicon, plan.conversation, [dict(o) for o in plan.operations])
        except Stopped as stopped:
            plan.status = Plan.REPLACED
            plan.save(update_fields=['status'])
            return plan, _body(f'Something changed since I prepared this, so I did nothing. {stopped.reason}')
        plan.refresh_from_db()
        return plan, _body('Something changed since I prepared this, so I did nothing. This is how it would go now.', {'type': 'plan', 'id': fresh.pk})
    suggestions = []
    mains = [e for e in plan.shown['effects'] if e.get('main')]
    if mains and len({(str(e['model']), e['id']) for e in mains}) == 1:
        thing = lexicon.thing(f'{mains[-1]["model"]["app_label"]}.{mains[-1]["model"]["model"]}')
        obj = thing.records().filter(pk=mains[-1]['id']).first()
        if obj is not None:
            plan.conversation.memory['record'] = [thing.key, obj.pk]
            suggestions = [say_step(thing, label, thing.handle(obj)) for label, _ in understand.next_steps(thing, obj)[:2]]
    made = [e for e in mains if e.get('made')]
    text = f'Done. {made[0]["display"]} is created.' if len(plan.operations) == 1 and made else f'Done{": " + made[0]["display"] if made else ""}.'
    return plan, _body(text, suggestions=suggestions)


# ------------------------------------------------- what a person could say


def _can_add(thing):
    from foundation.permissions import can

    return can(thing.user, thing.model, 'add') and bool(thing.writable(creating=True))


def starters(lexicon):
    """Four sentences that work for this person right now."""
    said = []
    if any(t.steps for t in lexicon.things):
        said.append('What needs my attention?')
    working = [t for t in lexicon.things if t.nav and t.current().exists()]
    working.sort(key=lambda t: (not t.workflow, not declared_views(t)))
    for thing in working:
        state = thing.schema.get('workflow')
        if state and state['field'] in thing.schema['list'].get('groupable', []):
            said.append(f'Show {thing.plural} by {lower(thing.fields[state["field"]]["label"])}')
            break
    for thing in working:
        for spec in query.declared_summaries(thing.model):
            if spec['aggregate'] == 'sum' and spec.get('tone') == 'danger' and spec['field'] in thing.fields:
                said.append(f'How much is {lower(words.reword(thing.model, spec["label"]))}?')
                break
        else:
            continue
        break
    adding = next((t for t in working if t.workflow and _can_add(t)), None) or next((t for t in lexicon.things if t.nav and _can_add(t)), None)
    if adding:
        said.append(f'New {adding.singular}')
    return said[:4]


def phrases(lexicon):
    """
    The start of everything Command can act on for this person, for completing what they type. One per
    line, each from the schema: "Approve disbursements …", "Show jobs by stage".
    """
    said = ['What needs my attention?', 'What can you do?', 'Undo that']
    for thing in lexicon.things:
        if not thing.nav:
            continue
        said += [f'Show {thing.plural}', f'Latest {thing.plural}', *([f'How many {thing.plural}'] if thing.plural.endswith('s') else [])]
        if thing.workflow:
            said += [f'Open {thing.plural}', *(f'{capital(thing.plural)} at {s["label"]}' for s in thing.states())]
            for t in thing.schema['workflow']['transitions']:
                said.append(f'{say_step(thing, t["label"], thing.singular)} ')
            said.append(f'What happened to {thing.singular} ')
        said += [f'{capital(thing.plural)} by {"month" if thing.fields[n]["type"] == "date" else lower(thing.fields[n]["label"])}' for n in thing.schema['list'].get('groupable', []) if thing.fields[n]['type'] != 'boolean']
        said += [f'{capital(thing.plural)}: {v["label"]}' for v in declared_views(thing) if len(v['label'].split()) > 1]
        amount = answers.money_field(thing)
        if amount and thing.workflow:
            said += [f'Total {thing.plural} this month', f'Biggest 5 {thing.plural}', f'{capital(thing.plural)} over ']
        if _can_add(thing):
            said.append(f'New {thing.singular} ')
        changeable = thing.writable(creating=False)
        for name, f in changeable.items():
            if f.get('people'):
                said.append(f'Assign {thing.singular} ')
        said += [f'How much is {lower(words.reword(thing.model, s["label"]))}?' for s in query.declared_summaries(thing.model) if s['aggregate'] == 'sum' and s['field'] in thing.fields and ',' not in s['label']]
    return list(dict.fromkeys(said))


def help_reply(lexicon):
    """What Command can do, for this person, in their own company's words. Every example runs."""
    asks, does, sections = [], [], []
    for thing in [t for t in lexicon.things if t.nav and t.current().exists()][:6]:
        amount = answers.money_field(thing)
        state = thing.schema.get('workflow')
        if state and state['field'] in thing.schema['list'].get('groupable', []):
            asks.append(f'{capital(thing.plural)} by {lower(thing.fields[state["field"]]["label"])}')
        if amount and answers.date_field(thing):
            asks.append(f'Total {thing.plural} this month compared with last month')
        elif not state:
            asks.append(f'How many {thing.plural}?')
        steps = [t for t in (state or {}).get('transitions', []) if t['to'] in state['path']] if state else []
        if steps:
            obj = next((o for o in thing.current().order_by('-pk')[:20] if understand.next_steps(thing, o)), None)
            if obj:
                does.append(say_step(thing, understand.next_steps(thing, obj)[0][0], thing.handle(obj)))
        if _can_add(thing) and thing.workflow:
            does.append(f'New {thing.singular}')
        people = next((n for n, f in thing.writable(creating=False).items() if f.get('people')), None)
        if people:
            obj = thing.current().order_by('-pk').first()
            does.append(f'Assign {thing.handle(obj)} to me' if obj and _me_among(thing, people) else f'{capital(thing.plural)} without a {lower(thing.fields[people]["label"])}')
    if asks:
        sections.append({'title': 'Ask', 'text': 'Counts, totals, comparisons and lists, read from the records you can open.', 'examples': asks[:4]})
    if does:
        sections.append({'title': 'Do', 'text': 'I show exactly what would change first. Nothing happens until you confirm.', 'examples': list(dict.fromkeys(does))[:5]})
    record = next((t.handle(o) for t in lexicon.things if t.workflow and t.nav for o in [t.current().order_by('-pk').first()] if o), None)
    if record:
        sections.append({'title': 'Look into one', 'text': 'Where it stands, what it waits for and who did what.', 'examples': [record, f'What happened to {record}?']})
    sections.append({'title': 'Keep going', 'text': 'Follow up in a few words: “only the ones over 1 lakh”, “by month”, “approve them”, “undo”.', 'examples': []})
    return _body('I work directly on your company’s records, with exactly the access you have.', {'type': 'help', 'sections': sections})


def _me_among(thing, name):
    rows = understand.linkable(thing, name)
    return rows is not None and hasattr(rows.model, 'user') and rows.filter(user=thing.user).exists()
