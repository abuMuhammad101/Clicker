"""
The database's own lock (billing 0009) on finance documents once they are
final, and on the account and tax a posted customer payment carries.
"""
from django.db import migrations

TABLES = [
    ('finance_supplierbill', 'posted,cancelled',
     'number,supplier_id,supplier_reference,bill_date,amount,sales_tax,amount_total,approved_by_id'),
    ('finance_supplierpayment', 'posted,cancelled',
     'number,supplier_bill_id,paid_from_id,payment_date,amount,tax_withheld,approved_by_id'),
    ('finance_expense', 'posted,cancelled',
     'number,expense_date,paid_from_id,amount,sales_tax,amount_total,approved_by_id'),
    ('finance_transfer', 'posted,cancelled', 'number,transfer_date,from_account_id,to_account_id,amount'),
    ('finance_reconciliation', 'done', 'account_id,statement_date,statement_balance'),
]
FORWARD = ''.join(
    f"CREATE TRIGGER {table}_final BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW "
    f"EXECUTE FUNCTION billing_keep_document('{states}', '{columns}');\n"
    for table, states, columns in TABLES
) + """
DROP TRIGGER billing_payment_final ON billing_payment;
CREATE TRIGGER billing_payment_final BEFORE UPDATE OR DELETE ON billing_payment FOR EACH ROW
    EXECUTE FUNCTION billing_keep_document('posted,cancelled',
        'number,customer_id,payment_date,amount,method,reference,posted_by_id,received_in_id,tax_withheld');
"""
REVERSE = ''.join(f'DROP TRIGGER {table}_final ON {table};\n' for table, _, _ in TABLES) + """
DROP TRIGGER billing_payment_final ON billing_payment;
CREATE TRIGGER billing_payment_final BEFORE UPDATE OR DELETE ON billing_payment FOR EACH ROW
    EXECUTE FUNCTION billing_keep_document('posted,cancelled',
        'number,customer_id,payment_date,amount,method,reference,posted_by_id');
"""


class Migration(migrations.Migration):
    dependencies = [('finance', '0001_initial'), ('billing', '0014_payment_received_in_payment_tax_withheld')]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
