"""
Reporting a goods invoice to FBR, to PRAL's "Technical Specification for DI
API" (v1.12, https://download1.fbr.gov.pk/Docs/20257301172130815TechnicalDocumentationforDIAPIV1.12.pdf)
and Chapter XIV of the Sales Tax Rules 2006.

Off until the server has the business's own token from PRAL
(CLICKER_FBR_TOKEN). The token is a secret: it is read from the environment,
never stored, shown or logged. CLICKER_FBR_SANDBOX (on by default) uses FBR's
test endpoint.

Not tried against FBR: that needs a registered business's token. The unit and
sale-type wording below must be checked against FBR's reference lists in the
sandbox before real use.
"""
import json
import logging
import urllib.error
import urllib.request
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import Business
from foundation import actions

log = logging.getLogger(__name__)

HOST = 'https://gw.fbr.gov.pk'
# Our units in FBR's words.
UNITS = {
    'piece': 'Numbers, pieces, units', 'kg': 'KG', 'g': 'Gram', 'packet': 'Packs', 'box': 'Numbers, pieces, units',
    'carton': 'Numbers, pieces, units', 'dozen': 'Dozen', 'litre': 'Liter', 'metre': 'Meter', 'hour': 'Others',
}
TIMEOUT = 15


class FbrError(Exception):
    """Why FBR didn't take an invoice, in words for the person who posted it."""


def configured():
    return bool(settings.CLICKER_FBR_TOKEN)


def _call(path, body):
    request = urllib.request.Request(
        HOST + path,
        data=json.dumps(body).encode(),
        headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {settings.CLICKER_FBR_TOKEN}'},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        refused = error.code == 401
        raise FbrError('FBR refused the token.' if refused else f'FBR answered with an error ({error.code}).') from None
    except (OSError, ValueError):
        raise FbrError('FBR couldn’t be reached.') from None


def _number(value):
    return float(Decimal(value).quantize(Decimal('0.01')))


def payload(bill, registration):
    """The invoice as FBR's postinvoicedata expects it, from what was frozen at posting."""
    business = Business.objects.get()
    buyer = bill.billed_to.get('fields', {})
    items = []
    for line in bill.lines.select_related('product', 'tax_rate').order_by('pk'):
        items.append({
            'hsCode': line.tax_code,
            'productDescription': line.description,
            'rate': f'{line.tax_percent.normalize():f}%',
            'uoM': UNITS.get(line.product.unit if line.product else 'piece', 'Others'),
            'quantity': float(line.quantity),
            'totalValues': _number(line.amount_value + line.tax_value),
            'valueSalesExcludingST': _number(line.amount_value),
            'fixedNotifiedValueOrRetailPrice': 0.0,
            'salesTaxApplicable': _number(line.tax_value),
            'salesTaxWithheldAtSource': 0.0,
            'extraTax': 0.0,
            'furtherTax': 0.0,
            'sroScheduleNo': '',
            'fedPayable': 0.0,
            'discount': 0.0,
            'saleType': line.tax_rate.sale_type,
            'sroItemSerialNo': '',
        })
    body = {
        'invoiceType': 'Sale Invoice',
        'invoiceDate': bill.issue_date.isoformat(),
        'sellerNTNCNIC': _digits(business.tax_number),
        'sellerBusinessName': bill.billed_from.get('name', ''),
        'sellerProvince': business.get_province_display(),
        'sellerAddress': ', '.join(part for part in (business.address, business.city) if part),
        'buyerNTNCNIC': _digits(buyer.get('tax_id', '')),
        'buyerBusinessName': bill.billed_to.get('name', ''),
        'buyerProvince': buyer.get('state', ''),
        'buyerAddress': ', '.join(part for part in (buyer.get('street', ''), buyer.get('city', '')) if part),
        'buyerRegistrationType': registration,
        'invoiceRefNo': '',
        'items': items,
    }
    if settings.CLICKER_FBR_SANDBOX:
        body['scenarioId'] = settings.CLICKER_FBR_SCENARIO
    return body


def _digits(number):
    """An NTN or CNIC as FBR takes it: digits only, an NTN without its check digit."""
    text = (number or '').strip()
    head, _, check = text.rpartition('-')
    if head.isdigit() and len(head) == 7 and len(check) == 1:
        text = head
    return ''.join(ch for ch in text if ch.isdigit())


def _registration(bill):
    number = _digits(bill.billed_to.get('fields', {}).get('tax_id', ''))
    if not number:
        return 'Unregistered'
    answer = _call('/dist/v1/Get_Reg_Type', {'Registration_No': number})
    kind = str(answer.get('REGISTRATION_TYPE', '')).lower()
    return 'Registered' if kind == 'registered' else 'Unregistered'


def submit(bill):
    """FBR's invoice number for a posted bill, or FbrError."""
    path = '/di_data/v1/di/postinvoicedata' + ('_sb' if settings.CLICKER_FBR_SANDBOX else '')
    answer = _call(path, payload(bill, _registration(bill)))
    result = answer.get('validationResponse') or {}
    number = answer.get('invoiceNumber')
    if result.get('statusCode') == '00' and number:
        return str(number)
    reasons = [result.get('error')] + [row.get('error') for row in result.get('invoiceStatuses') or []]
    reason = '; '.join(dict.fromkeys(str(r) for r in reasons if r)) or 'no reason given'
    raise FbrError(f'FBR didn’t accept it: {reason}')


def send(ctx, bill):
    """Report `bill` and keep FBR's number on it. Call with the bill's row locked."""
    number = submit(bill)
    actions.change(
        ctx, bill, summary=f'Reported to FBR as {number}',
        fbr_number=number, fbr_sent_at=timezone.now(), fbr_error='',
    )


def send_after_posting(ctx, bill_id):
    """Run once posting has committed: a failure leaves the invoice posted and says why, to be sent again."""
    from .models import Bill

    try:
        with transaction.atomic():
            bill = Bill.objects.select_for_update().get(pk=bill_id)
            if bill.fbr_due():
                send(ctx, bill)
    except FbrError as error:
        Bill.objects.filter(pk=bill_id).update(fbr_error=str(error)[:500])
    except Exception:  # noqa: BLE001 — the invoice is already posted; never turn that into a failure
        log.exception('Could not report invoice %s to FBR', bill_id)
        Bill.objects.filter(pk=bill_id).update(fbr_error='It couldn’t be sent. Try again.')
