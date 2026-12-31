"""The accounts automatic entries need. An owner may rename or renumber them; their keys don't change."""

# key: (code, name, kind)
SYSTEM = {
    'unassigned_money': ('1090', 'Money received or paid, account not recorded', 'asset'),
    'receivable': ('1200', 'Customers owe', 'asset'),
    'tax_withheld_by_customers': ('1300', 'Tax withheld by customers', 'asset'),
    'input_tax': ('1310', 'Sales tax paid on purchases', 'asset'),
    'inventory': ('1350', 'Stock on hand', 'asset'),
    'customer_costs': ('1400', 'Costs paid for customers', 'asset'),
    'payable': ('2100', 'You owe suppliers', 'liability'),
    'sales_tax': ('2200', 'Sales tax charged', 'liability'),
    'tax_withheld': ('2210', 'Tax you withheld, to deposit', 'liability'),
    'unassigned_costs': ('2900', 'Costs paid for customers, account not recorded', 'liability'),
    'opening': ('3000', 'Owner’s equity and opening balances', 'equity'),
    'sales': ('4000', 'Sales', 'income'),
    'sales_returns': ('4100', 'Sales credits and corrections', 'income'),
    'cogs': ('5000', 'Cost of goods sold', 'expense'),
    'stock_loss': ('6800', 'Stock lost or damaged', 'expense'),
    'bad_debts': ('6900', 'Bad debts written off', 'expense'),
}
