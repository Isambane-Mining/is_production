# Diesel Receipt scanning

Attaching a scanned Daily Diesel Sheet (PDF or photo) to **Diesel Receipt Image**
reads the sheet and offers to fill in the form. It runs on the server with no
outside service. It won't get every handwritten digit right, so each value is
marked **OK**, **Check** or **Not found**, and the clerk fixes the flagged ones.

## What gets filled in, and how

| Field | Source |
|---|---|
| Diesel Receipt Number | The printed red serial, read by Tesseract. |
| Diesel Bowser | The digits of the fleet number. Letters aren't read, so `IS0126` is matched on its `126`. |
| Site | The matched bowser's location. Fallback: the clerk's last receipt (flagged). |
| Diesel Receipt Tank | Only when the site has exactly one tank. |
| Date & Time | Time from the TIME column. The date is read when legible; otherwise it's left blank. |
| Hours/Km, readings | Handwritten digits. |
| Diesel Operator | RECEIVED BY, then ISSUED BY. Only exact employee numbers count; see below. |

Checks that flag likely mistakes:

- **Readings vs total**: closing minus opening must match the sheet's total within 1 L.
  If one of the three was read unsure, it's worked out from the other two (flagged).
- **Operator**: employee numbers sit close together (2741, 2742, 2743 can all be real
  people), so there's no guessing. An exact match on someone who has done diesel
  receipts before is OK. An exact match on anyone else is flagged. A number one digit
  away from a known operator is suggested and flagged.
- **Duplicates**: a warning if the receipt number has already been captured.
- **Extra rows**: a warning if the sheet has more than one filled-in row (only the first is read).

## How the reading works

`sheet_reader.py`, plain image processing:

1. PDF or photo → image at 300 dpi; slight tilt straightened.
2. The table is found from its long lines (OpenCV). The page is turned until Tesseract finds the printed column headings.
3. Each handwritten cell: grid lines erased, writer's slant corrected, ink cut into single digits, each digit classified by a small neural network trained on MNIST handwritten digits (`digit_model.npz`, run with numpy). Every digit gets a confidence; below 0.8 the field is flagged.
4. Expected digit counts (from recent receipts) help split digits that touch.

`receipt_scan.py` cleans the values, runs the checks, and does the matching. `diesel_receipt.py` connects it to Frappe.

## Setup

```bash
sudo apt install tesseract-ocr
cd ~/frappe-bench
bench pip install opencv-python-headless pytesseract pypdfium2
bench restart
```

No new fields, so no `bench migrate`.

## Tests

```bash
# No bench needed
python -m unittest discover -s tests/diesel_receipt
node --test tests/diesel_receipt/test_form.cjs

# Also read a real scan (kept out of the repo: it has employee numbers and signatures)
DIESEL_SHEET_06567=/path/to/06567.pdf python -m unittest discover -s tests/diesel_receipt

# Inside a bench (needs: bench --site <site> set-config allow_tests true)
bench --site <site> run-tests --module is_production.production.doctype.diesel_receipt.test_diesel_receipt

# A real scan against your site's own records
DIESEL_SHEET=/path/to/06567.pdf bench --site <site> run-tests \
    --module is_production.production.doctype.diesel_receipt.test_diesel_receipt --test test_real_scan
```

The tests draw their own Daily Diesel Sheet (`tests/diesel_receipt/make_sheet.py`).

## Retraining the digit model

See `train_digit_model.py`. It isn't needed to run the app, since the weights are committed.
