"""
The database's own rules for the books: a posted entry and its lines are never
rewritten or removed, and an entry can't become posted unless it balances.
"""
from django.db import migrations

FORWARD = """
CREATE FUNCTION ledger_keep_entry() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.state = 'posted' THEN RAISE EXCEPTION 'A posted journal entry can''t be removed'; END IF;
        RETURN OLD;
    END IF;
    IF OLD.state = 'posted' AND (OLD.number, OLD.entry_date, OLD.memo, OLD.kind, OLD.source, OLD.source_id, OLD.reverses_id, OLD.amount, OLD.state)
            IS DISTINCT FROM (NEW.number, NEW.entry_date, NEW.memo, NEW.kind, NEW.source, NEW.source_id, NEW.reverses_id, NEW.amount, NEW.state) THEN
        RAISE EXCEPTION 'A posted journal entry can''t be changed: reverse it';
    END IF;
    IF OLD.state <> 'posted' AND NEW.state = 'posted' AND (
        SELECT COALESCE(SUM(debit), 0) <> COALESCE(SUM(credit), 0) OR COUNT(*) < 2
        FROM ledger_journalline WHERE entry_id = NEW.id
    ) THEN
        RAISE EXCEPTION 'A journal entry posts only when its debits equal its credits';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE FUNCTION ledger_keep_lines() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND EXISTS (SELECT 1 FROM ledger_journalentry WHERE id = OLD.entry_id AND state = 'posted') THEN
        RAISE EXCEPTION 'The lines of a posted journal entry can''t be changed or removed';
    END IF;
    IF TG_OP <> 'DELETE' AND EXISTS (SELECT 1 FROM ledger_journalentry WHERE id = NEW.entry_id AND state = 'posted') THEN
        RAISE EXCEPTION 'A line can''t be added to a posted journal entry';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER ledger_entry_final BEFORE UPDATE OR DELETE ON ledger_journalentry FOR EACH ROW
    EXECUTE FUNCTION ledger_keep_entry();
CREATE TRIGGER ledger_line_final BEFORE INSERT OR UPDATE OR DELETE ON ledger_journalline FOR EACH ROW
    EXECUTE FUNCTION ledger_keep_lines();
"""

REVERSE = """
DROP TRIGGER ledger_entry_final ON ledger_journalentry;
DROP TRIGGER ledger_line_final ON ledger_journalline;
DROP FUNCTION ledger_keep_entry();
DROP FUNCTION ledger_keep_lines();
"""


class Migration(migrations.Migration):
    dependencies = [('ledger', '0001_initial')]

    # `%` is doubled for the driver, which reads it as a parameter marker.
    operations = [migrations.RunSQL([(FORWARD.replace('%', '%%'), [])], [(REVERSE, [])])]
