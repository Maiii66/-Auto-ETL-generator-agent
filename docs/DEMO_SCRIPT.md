# 10-Minute Demo Script

## Before the demo

- Start PostgreSQL, the worker, file/Excel watchers, and Streamlit UI. Leave
  `ENABLE_POSTGRES_SOURCE` disabled.
- Make sure `applications.csv`, `employees.csv`, and `assignments.csv` are in
  `data/incoming_csv` or ready to upload. Also have mapped `app_performance_*.csv` and
  `app_feedback_*.csv` files available, plus a writable Excel workbook with an `employees` sheet
  and unique `emp_id` values.
- Enter the demo approver name in the sidebar. Confirm the warehouse and Docker sandbox are ready.

## Timeline

### 0:00-1:00 — Overview and approval gates

Show Overview and explain that CSV/Excel files are the configured sources, PostgreSQL is the
warehouse, and both processing and final load have explicit audited approvals.

### 1:00-2:00 — One-click parent files

Open **Data Sources → Upload files**. Select `applications.csv`, `employees.csv`, and
`assignments.csv` together. Review the target previews and click **Upload and start processing**.
Point out that the runs follow applications → employees → assignments load order and the UI reports
run numbers.

### 2:00-3:00 — Pipeline and healing

Open **Pipeline Runs**. Follow the started runs through profiling, code generation, sandbox QA,
and any healing attempt. Explain that generated code is isolated and retries are bounded.

### 3:00-4:00 — Final Approval

Open **Final Approval**, review the QA counts and sample rows, and click **Approve load** for the
successful parent runs. Confirm that the audit records retain the approver name.

### 4:00-5:00 — Performance data

Upload a mapped `app_performance_*.csv` in **Data Sources** and use **Upload and start processing**.
Follow its run in Pipeline Runs and approve it from **Final Approval** when QA passes.

### 5:00-6:00 — Feedback data

Upload a mapped `app_feedback_*.csv` the same way. Explain that duplicate reviews use the mapping's
insert-ignore policy, then follow and approve the run.

### 6:00-7:00 — Connect and initially load Excel

In **Connected Excel workbooks**, select the workbook path and the `employees` sheet. Choose
`it.employees`, select `emp_id` as the key column, leave **Load existing rows now** on, and connect.
Show its single new Inbox card, start it with the sidebar approver, follow the run, and approve the
load if time permits.

### 7:00-8:00 — Excel cell change

Change one employee cell in Excel and press Ctrl+S. Within the watcher interval, show the new Inbox
card marked **Changed in Excel** and its exact cell address, old value, and new value. Save again
without changing any cells and show that no additional card appears.

### 8:00-9:00 — Department-scoped questions

In **Ask Your Data**, ask one question each for IT, Sales, and General. Point out that IT sees
masked employee details and that query roles are read-only and department-scoped.

### 9:00-10:00 — Audit Logs and close

Open **Audit Logs** and show start approval, final load approval, run outcomes, and the recorded
approver. Close with the known limits: this is a local demo, connected workbook paths are machine
local, and failed/unmapped files require a human decision.

## If something needs intervention

- An unmapped notification cannot start. Use its **Choose where this data goes** panel to select an
  existing table, or dismiss it.
- A problem run can be retried where allowed or dismissed with the sidebar approver name; the
  decision is written to the audit log.
- If Docker, the LLM provider, or warehouse is unavailable, use the corresponding health/status
  message rather than bypassing either approval gate.
