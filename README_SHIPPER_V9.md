# DS Express V9 — Continuous mobile camera and live office verification

Requires DS Express V8 installed locally. This update has no new database models or migrations.
- Shipper home and navigation scan actions start the rear camera immediately. Close with X to return to the ordinary page/manual input. Use the flash control where the camera track supports torch.
- Green tick and beep after valid barcode lookup; red cross and retry after invalid scans. Keep the existing COD, reason and proof/photo forms. After successful save, automatically open the camera for the next parcel. The same scan is not submitted twice.
- Office: Quick Actions > Verify Shipper. Open the same batch on the PC and phone. Add physical scans one at a time on the PC with the existing live scan panel. Both devices see the same actual batch verification records and counts. Corrections and final confirmation still require the latest state. Nothing automatically clears COD.
- Retains V8 pickup, office acknowledgment, reporting, and all prior COD reconciliation features.
- Camera needs HTTPS and permission. Torch depends on browser/device support; unsupported devices show the control disabled. Some mobile browsers need a tap to unlock sound or camera. No physical-phone test performed.
- Deployment: use the scoped installer and push script supplied in the ZIP, then the Ubuntu deployment. Do not overwrite server-only settings or database. Do not use git add . or git reset --hard.
