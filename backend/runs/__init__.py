"""The run service: HIPPO inside Horizon.

The pipeline (``pipeline/``) reads one PDF and stores nothing. This service keeps
the *runs*: every policy PDF it receives, the pipeline's answer, and whether an
employee stored the result (then it is one of HIPPO's policies). It

- takes PDFs from Horizon's mail handler (POST /inbox),
- reads each one with the pipeline API (POST /policies), with this project's
  own settings (hyperparams.py),
- keeps the run in its own database (``RunStore``: PostgreSQL, or SQLite locally),
- reports each run to Horizon's board, with a link to its page: /runs/<id>,
- serves the runs to the web page (/api/runs/...), where an employee corrects and
  stores the result or reads the PDF again,
- answers other apps' lookups of a stored policy by its number (GET /api/records;
  HIRO checks premium invoices against them).

Horizon keeps only the card: status, one line of text and the link.

    python -m runs        # settings from environment variables (runs/settings.py)
"""
