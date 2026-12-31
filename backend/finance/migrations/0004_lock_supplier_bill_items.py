"""The items of a supplier bill are as fixed as the bill once it has left draft and been approved."""
from django.db import migrations

FORWARD = """
CREATE FUNCTION finance_keep_bill_items() RETURNS trigger AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND EXISTS (SELECT 1 FROM finance_supplierbill WHERE id = OLD.bill_id AND state IN ('posted', 'cancelled')) THEN
        RAISE EXCEPTION 'The items of a final supplier bill can''t be changed or removed';
    END IF;
    IF TG_OP <> 'DELETE' AND EXISTS (SELECT 1 FROM finance_supplierbill WHERE id = NEW.bill_id AND state IN ('posted', 'cancelled')) THEN
        RAISE EXCEPTION 'An item can''t be added to a final supplier bill';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER finance_supplierbillline_final BEFORE INSERT OR UPDATE OR DELETE ON finance_supplierbillline FOR EACH ROW
    EXECUTE FUNCTION finance_keep_bill_items();
"""
REVERSE = """
DROP TRIGGER finance_supplierbillline_final ON finance_supplierbillline;
DROP FUNCTION finance_keep_bill_items();
"""


class Migration(migrations.Migration):
    dependencies = [('finance', '0003_alter_supplierbill_amount_and_more')]

    operations = [migrations.RunSQL([(FORWARD.replace('%', '%%'), [])], [(REVERSE, [])])]
