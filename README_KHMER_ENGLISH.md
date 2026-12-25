# DS Express — English / Khmer & mobile live-scan release

## Language support

- EN / ខ្មែរ switch is available in staff navigation, staff login, customer portal (mobile and desktop), and shipper application.
- Each browser remembers its selected language in a first-party cookie. Staff and customer pages default to English; the shipper app retains its prior default of Khmer until a language is chosen.
- Changing language reloads the current page. Save unfinished form edits before switching languages.
- UI labels, headings, menus, buttons, common statuses, confirmations, filters, many help messages and the live-scan workflow are localized. Print views use the currently selected language; the switch is hidden in printed output.
- The translation catalog is local, without an external translation API. It is shared with the existing shipper translations.
- Khmer fonts (Noto Sans Khmer, regular and bold) are included with their license. No external font CDN is needed.
- Order tracking IDs, database status codes, names, phone numbers, monetary amounts, form option values, customer-entered notes, and business operations are not translated or altered.
- Some specialized JS-generated text, advanced instructions, backend errors and export contents may still be English. These are fallback strings, not changed application behavior. Export column formats and imported Excel schemas are intentionally kept intact for compatibility.

## Install

Back up your source code and production database before deploying. The cumulative update ZIP is designed for both the original attached project and the earlier mobile/live-scan release. Extract it into the directory containing manage.py, preserving your production settings, database, media, and virtual environment. Full source ZIP is supplied separately.

Run these commands using your normal production Python environment:

```bash
python manage.py check
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py test accounts.test_ds_language accounts.test_live_scan
```

Restart the normal DS Express service. If necessary clear browser/static caches or refresh the page. No new migration is needed solely for language support, but the cumulative package includes the earlier live-scan migration.

## Live scan in different languages

Log in using the same individual staff account and open the same assignment workflow on PC and phone. Choose either language on either device; both still see the same account-specific draft. On PC open PC Scanner, scan with a keyboard-wedge scanner configured with Enter suffix. Review and confirm on your phone. The UI language does not change the shared scan queue.

## Verification

- Django system check and all 164 project-root templates compiled.
- Automated language tests cover preference and fallback, Khmer rendering of status and forms without changing submitted values, login, staff and public portal rendering, Khmer/English cross-device scan queue.
- Previous four live scan integration tests retained.
- JavaScript syntax checks for language script, locale dictionary, and live-scan script.
- Browser/actual phone and physical barcode scanner testing is still required before live rollout. The browser executable in the workspace could not launch during the prior update.
- No deployment to the live site has been performed.

For previous mobile and scanner setup, also read README_MOBILE_LIVE_SCAN.md.
