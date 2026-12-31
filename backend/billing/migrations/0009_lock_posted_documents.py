"""
The database's own lock on financial documents once they are final, under the
app's rules: a posted or cancelled invoice or payment, and a decided credit,
can't be rewritten or removed by any code path, a shell or a SQL console. What
still moves is what settling a document moves: paid, reduced, and posted to
cancelled.
"""
from django.db import migrations

FUNCTIONS = """
CREATE FUNCTION billing_keep_document() RETURNS trigger AS $$
DECLARE
    old_row jsonb := to_jsonb(OLD);
    new_row jsonb;
    frozen text;
BEGIN
    IF NOT (old_row ->> 'state' = ANY (string_to_array(TG_ARGV[0], ','))) THEN
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION '% % is final and can''t be removed', TG_TABLE_NAME, OLD.id;
    END IF;
    new_row := to_jsonb(NEW);
    FOREACH frozen IN ARRAY string_to_array(TG_ARGV[1], ',') LOOP
        -- Posting writes the two parties' details just after the state: empty may be filled, once.
        IF old_row -> frozen IS DISTINCT FROM new_row -> frozen AND old_row -> frozen IS DISTINCT FROM '{}'::jsonb THEN
            RAISE EXCEPTION '% % is final: % can''t be changed', TG_TABLE_NAME, OLD.id, frozen;
        END IF;
    END LOOP;
    IF old_row ->> 'state' <> new_row ->> 'state'
       AND NOT (old_row ->> 'state' = 'posted' AND new_row ->> 'state' = 'cancelled') THEN
        RAISE EXCEPTION '% % is final: its state can''t go back', TG_TABLE_NAME, OLD.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE FUNCTION billing_keep_lines() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND EXISTS (SELECT 1 FROM billing_bill WHERE id = OLD.bill_id AND state <> 'draft') THEN
        RAISE EXCEPTION 'The lines of a final invoice can''t be changed or removed';
    END IF;
    IF TG_OP <> 'DELETE' AND EXISTS (SELECT 1 FROM billing_bill WHERE id = NEW.bill_id AND state <> 'draft') THEN
        RAISE EXCEPTION 'A line can''t be put on a final invoice';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE FUNCTION billing_keep_allocation() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'A payment allocation is reversed, never removed';
    END IF;
    IF (OLD.payment_id, OLD.bill_id, OLD.amount) IS DISTINCT FROM (NEW.payment_id, NEW.bill_id, NEW.amount)
       OR (OLD.reversed AND NOT NEW.reversed) THEN
        RAISE EXCEPTION 'A payment allocation can only be reversed';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER billing_bill_final BEFORE UPDATE OR DELETE ON billing_bill FOR EACH ROW
    EXECUTE FUNCTION billing_keep_document('posted,cancelled',
        'number,customer_id,issue_date,due_date,amount_total,amount_tax,billed_to,billed_from,posted_by_id');
CREATE TRIGGER billing_payment_final BEFORE UPDATE OR DELETE ON billing_payment FOR EACH ROW
    EXECUTE FUNCTION billing_keep_document('posted,cancelled',
        'number,customer_id,payment_date,amount,method,reference,posted_by_id');
CREATE TRIGGER billing_adjustment_final BEFORE UPDATE OR DELETE ON billing_adjustment FOR EACH ROW
    EXECUTE FUNCTION billing_keep_document('approved,rejected', 'number,bill_id,amount,kind,reason');
CREATE TRIGGER billing_billline_final BEFORE INSERT OR UPDATE OR DELETE ON billing_billline FOR EACH ROW
    EXECUTE FUNCTION billing_keep_lines();
CREATE TRIGGER billing_allocation_final BEFORE UPDATE OR DELETE ON billing_paymentallocation FOR EACH ROW
    EXECUTE FUNCTION billing_keep_allocation();
"""

REVERSE = """
DROP TRIGGER billing_bill_final ON billing_bill;
DROP TRIGGER billing_payment_final ON billing_payment;
DROP TRIGGER billing_adjustment_final ON billing_adjustment;
DROP TRIGGER billing_billline_final ON billing_billline;
DROP TRIGGER billing_allocation_final ON billing_paymentallocation;
DROP FUNCTION billing_keep_document();
DROP FUNCTION billing_keep_lines();
DROP FUNCTION billing_keep_allocation();
"""


class Migration(migrations.Migration):
    dependencies = [('billing', '0008_bill_amount_tax_bill_billed_from_billline_tax_code_and_more')]

    # `%` is doubled for the driver, which reads it as a parameter marker.
    operations = [migrations.RunSQL([(FUNCTIONS.replace('%', '%%'), [])], [(REVERSE, [])])]
