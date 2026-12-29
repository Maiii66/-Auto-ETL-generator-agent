# Excel Intake Review

## Scenario-breaking defects found and fixed

1. **Connected workbook processing passed a display label as the file name.** Notification
   objects use names such as `hr.xlsx / employees`, which is not a supported extension. The
   profiler now reads the immutable version file by its real `.xlsx` path and selected sheet;
   snapshot CSVs are read by their `.csv` paths.
2. **Workbook target selection reused the first mapping's metadata.** A workbook targeting
   `it.employees` could inherit the applications key and load mode. Target routing now returns
   the mapping entry for the selected, allow-listed target.
3. **Final load discarded workbook routing details.** The loader now passes notification details
   and `target_override` to mapping resolution, so connected workbooks and Inbox-selected targets
   remain mapped through approval and load.
4. **Connecting a workbook had no explicit initial-load choice or immediate baseline.** The tab
   now offers “Load existing rows now” (on by default). On creates the initial Inbox item; off
   records the current snapshot and baseline without creating an Inbox item, so later edits are
   still diffed correctly.
5. **Fast successive workbook versions could overwrite a saved run input.** Version names used
   only second precision. They now include microseconds.
6. **A save with unchanged contents but a new modification time was repeatedly re-read.** The
   unchanged-content path now advances the stored modification time and check timestamp without
   creating a notification.
7. **The file watcher only retried `PermissionError` while waiting for stable input.** It now
   handles other filesystem `OSError` lock/access conditions through the same bounded retry path.
   `~$` Excel temporary files remain excluded by the shared supported-file check.
8. **The Excel connection instructions were only a generic caption.** The tab now has the
   requested “How to connect your Excel file” help text with the Shift/right-click/Copy as path
   steps.

## Verified flow and remaining limits

- XLSX uploads use the CSV upload registration path and source mappings, then can use the same
  one-click start action.
- The connected workbook watcher remains an independent thread; disabling the optional
  PostgreSQL source watcher does not disable it.
- Connected-workbook notifications already expose cell address, old value, and new value in the
  Inbox; this review preserves that display.
- The integration-style test uses a temporary `.xlsx` workbook and in-memory database/notification
  fakes to assert one exact `B2` change notification and no second notification after an unchanged
  save.
- PostgreSQL loading, Excel/Windows file-lock semantics, and the 10-second desktop timing target
  were not exercised because database/UI/watcher commands were prohibited.
