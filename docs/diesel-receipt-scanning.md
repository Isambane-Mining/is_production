# Diesel Receipt scanning

Attaching a scanned Daily Diesel Sheet (PDF or photo) to **Diesel Receipt Image**:

- reads the printed **receipt number**,
- suggests the **site, bowser, tank, operator and date** from receipt history,
- shows a **crop of each handwritten cell under its field**, so the clerk types
  the hours, readings and time straight from it.

Handwriting is not read: it varies too much to trust, so the clerk types those
values. Nothing is saved automatically. Everything runs on the server with no
outside service.

## Where each value comes from

| Field | Source | Marked |
|---|---|---|
| Diesel Receipt Number | The red printed serial, read by Tesseract | OK (Check if already captured) |
| Site | The site of the receipts numbered within 50 of this one. Receipt books go to one site at a time | OK if at least 3 nearby receipts and 80% agree, else Check |
| Diesel Bowser | The bowser most used at that site in its last 30 receipts | OK if it's the only one used there, else Check |
| Diesel Receipt Tank | The site's only tank, else the one usually used with that bowser | OK / Check |
| Diesel Operator | The active employee who did most of the site's last 30 receipts | OK if the only one, else Check |
| Date | Between the dates of the receipts either side of it in the same book. The time is typed | Check |
| Hours/Km, Opening, Closing | Typed from the crops beside the fields | |
| Litres Dispensed | Calculated as before. The crop of the sheet's TOTAL appears under it to compare | |

Other checks: a warning if the receipt number was already captured.

### Sheets with several rows

A Daily Diesel Sheet often has vehicle refuels and a bowser refill on the same
page. Every filled-in row is cut out; the row with the widest TOTAL (a refill is
thousands of litres, a refuel two or three digits) is suggested, and the dialog
shows each row so the clerk can pick another. The crops under the fields follow
the choice.

### Printed bulk delivery tickets

A scan with no diesel-sheet table is read as a printed delivery ticket (e.g. PTA
Petroleum): delivery number (kept as printed, e.g. `38`), date and start time,
opening and closing totals and delivered litres, all by Tesseract. The readings
are OK when closing - opening equals the delivered litres; a trailing "L" misread
as "1" is corrected by that check. Site, bowser, tank and operator come from
history as for sheets; hours are typed.

## How the reader works

All of it is in `diesel_receipt.py`, the doctype's controller.

1. PDF or photo → image at 300 dpi; slight tilt straightened.
2. The table is found from its long lines (OpenCV). The page is turned until
   Tesseract finds the printed column headings, and each column is matched
   to its heading. A column whose heading was cropped off is placed from its
   neighbours.
3. The red serial number (top right) is isolated by colour and read by Tesseract.
4. Each handwritten cell, the date and the serial number are cut out as small
   JPEGs (about 70 KB per sheet in all).

The suggestions from history come from plain functions in the same file that
make no Frappe calls, so they're tested without a bench. OpenCV and numpy are
imported on the first scan, so the form still works on a server without them.
The form's styles are the `.diesel-scan-*` classes in `public/css/dashboards.css`.

## Setup

```bash
sudo apt install tesseract-ocr
cd ~/frappe-bench
bench pip install opencv-python-headless pytesseract pypdfium2
bench restart
```

## Tests

```bash
# No bench needed
python -m unittest discover -s tests/diesel_receipt
node --test tests/diesel_receipt/test_form.cjs

# Also read real scans (kept out of the repo: they hold employee numbers and signatures)
DIESEL_SHEET_06567=/path/06567.pdf DIESEL_SHEET_04669=/path/04669.pdf DIESEL_SHEET_06339=/path/06339.pdf \
DIESEL_TICKET_38=/path/ticket-38.pdf python -m unittest discover -s tests/diesel_receipt

# Inside a bench (needs: bench --site <site> set-config allow_tests true)
bench --site <site> run-tests --module is_production.production.doctype.diesel_receipt.test_diesel_receipt
```

The tests draw their own Daily Diesel Sheet (`tests/diesel_receipt/make_sheet.py`),
with each column in its own colour so a test can tell which column a crop came from.
