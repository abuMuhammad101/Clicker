"""
Command's API. Everything here belongs to the person signed in: another
person's conversation or plan is a 404, like any record they can't see.

    GET    /api/command/                      starters, phrases to complete, past conversations
    POST   /api/command/                      {text, conversation?, context?}: say something
    GET    /api/command/<id>/                 one conversation, with every turn
    DELETE /api/command/<id>/                 forget a conversation (what was done stays on the audit trail)
    POST   /api/command/plans/<id>/           {do: "confirm" | "dismiss" | "undo"}

No record is read or written here except through `data`: see `command.plans`
and `command.reading`. "View as role" sends no writes, so Command is read
only (and says nothing) while a role is being viewed.
"""
import re

from django.db import transaction
from django.http import Http404
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from foundation.actions import Refused
from foundation.audit import client_ip

from . import engine, language
from .lexicon import Lexicon
from .models import Conversation, Plan, Turn
from .plans import card

MAX_TEXT = 500
MAX_TURNS = 200
SHOWN_CONVERSATIONS = 60
DOES = {'confirm': (Plan.PROPOSED,), 'dismiss': (Plan.PROPOSED,), 'undo': (Plan.DONE,)}


def _turns(conversation, turns):
    """Turns as the page draws them; a plan's card is always the plan as it is now, never as it was said."""
    plans = {plan.pk: plan for plan in conversation.plans.all()}
    shown = []
    for turn in turns:
        body = dict(turn.body)
        body['blocks'] = [card(plans[b['id']]) if b['type'] == 'plan' else b for b in body.get('blocks', []) if b['type'] != 'plan' or b['id'] in plans]
        shown.append({'id': turn.pk, 'speaker': turn.speaker, 'text': turn.text, 'at': turn.created_at.isoformat(), **({'body': body} if turn.speaker == Turn.COMMAND else {})})
    return shown


def _summary(conversation):
    return {'id': conversation.pk, 'title': conversation.title, 'updated_at': conversation.updated_at.isoformat()}


def _mine(request, pk, lock=False):
    rows = Conversation.objects.filter(user=request.user)
    conversation = (rows.select_for_update() if lock else rows).filter(pk=pk).first()
    if conversation is None:
        raise Http404
    return conversation


def _title(text):
    title = re.sub(r'\s+', ' ', text).strip(' ?.!')
    title = title if len(title) <= 60 else f'{title[:57].rsplit(" ", 1)[0]}…'
    return title[:1].upper() + title[1:] or 'Conversation'


def _say(conversation, body):
    text = body.pop('text')
    return Turn.objects.create(conversation=conversation, speaker=Turn.COMMAND, text=text, body=body)


class CommandView(APIView):
    def get(self, request):
        lexicon = Lexicon(request.user)
        return Response({
            'starters': [*engine.starters(lexicon), 'What can you do?'],
            'phrases': engine.phrases(lexicon),
            'conversations': [_summary(c) for c in Conversation.objects.filter(user=request.user)[:SHOWN_CONVERSATIONS]],
        })

    def post(self, request):
        unknown = set(request.data) - {'text', 'conversation', 'context'}
        if unknown:
            raise ValidationError({name: ['Not part of a message.'] for name in sorted(unknown)})
        text = request.data.get('text')
        if not isinstance(text, str) or not language.tidy(text):
            raise ValidationError({'text': ['Say what you need.']})
        if len(text) > MAX_TEXT:
            raise ValidationError({'text': [f'Keep it under {MAX_TEXT} characters.']})
        pk = request.data.get('conversation')
        if pk is not None and (not isinstance(pk, int) or isinstance(pk, bool)):
            raise ValidationError({'conversation': ['Send a conversation’s id.']})
        # One transaction: what was said, what it did and the reply are kept together or not at all.
        with transaction.atomic():
            conversation = _mine(request, pk, lock=True) if pk is not None else Conversation.objects.create(user=request.user, title=_title(text))
            if conversation.turns.count() >= MAX_TURNS:
                raise Refused('This conversation is full. Start a new one.')
            said = Turn.objects.create(conversation=conversation, speaker=Turn.PERSON, text=text.strip())
            body = engine.reply(request.user, conversation, text, request.data.get('context'), client_ip(request))
            answer = _say(conversation, body)
            conversation.save()
        settled = [card(p) for p in conversation.plans.all()]
        return Response({'conversation': _summary(conversation), 'turns': _turns(conversation, [said, answer]), 'plans': settled})


class ConversationView(APIView):
    def get(self, request, pk):
        conversation = _mine(request, pk)
        return Response({'conversation': _summary(conversation), 'turns': _turns(conversation, conversation.turns.all())})

    def delete(self, request, pk):
        _mine(request, pk).delete()
        return Response(status=204)


class PlanView(APIView):
    def post(self, request, pk):
        do = request.data.get('do')
        if do not in DOES or set(request.data) != {'do'}:
            raise ValidationError({'do': ['Send confirm, dismiss or undo.']})
        with transaction.atomic():
            # The row lock is what makes a double click, or two open tabs, run a plan once.
            plan = Plan.objects.select_for_update(of=('self',)).select_related('conversation').filter(pk=pk, conversation__user=request.user).first()
            if plan is None:
                raise Http404
            if plan.status not in DOES[do]:
                raise Refused('This has already been settled. Ask again if you still want it.')
            plan, body = engine.settle(Lexicon(request.user), plan, do, client_ip(request))
            conversation = plan.conversation
            answer = _say(conversation, body)
            conversation.save()
        return Response({'conversation': _summary(conversation), 'turns': _turns(conversation, [answer]), 'plans': [card(p) for p in conversation.plans.all()]})
