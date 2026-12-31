"""The database's lock (see 0009) on FBR's number once it is given, and on a credit note's figures once approved."""
from django.db import migrations

FORWARD = """
CREATE FUNCTION billing_keep_fbr_number() RETURNS trigger AS $$
BEGIN
    IF OLD.fbr_number <> '' AND NEW.fbr_number IS DISTINCT FROM OLD.fbr_number THEN
        RAISE EXCEPTION 'billing_bill % is reported to FBR: its number can''t be changed', OLD.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER billing_bill_fbr BEFORE UPDATE ON billing_bill FOR EACH ROW
    EXECUTE FUNCTION billing_keep_fbr_number();
DROP TRIGGER billing_adjustment_final ON billing_adjustment;
CREATE TRIGGER billing_adjustment_final BEFORE UPDATE OR DELETE ON billing_adjustment FOR EACH ROW
    EXECUTE FUNCTION billing_keep_document('approved,rejected', 'number,bill_id,amount,kind,reason,noted');
"""

REVERSE = """
DROP TRIGGER billing_bill_fbr ON billing_bill;
DROP FUNCTION billing_keep_fbr_number();
DROP TRIGGER billing_adjustment_final ON billing_adjustment;
CREATE TRIGGER billing_adjustment_final BEFORE UPDATE OR DELETE ON billing_adjustment FOR EACH ROW
    EXECUTE FUNCTION billing_keep_document('approved,rejected', 'number,bill_id,amount,kind,reason');
"""


class Migration(migrations.Migration):
    dependencies = [('billing', '0011_adjustment_noted_bill_fbr_error_bill_fbr_number_and_more')]

    # `%` is doubled for the driver, which reads it as a parameter marker.
    operations = [migrations.RunSQL([(FORWARD.replace('%', '%%'), [])], [(REVERSE, [])])]
