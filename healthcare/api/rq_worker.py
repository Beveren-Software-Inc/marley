"""RQ worker bootstrap for Healthcare Oracle import / reconcile jobs.

Long-lived workers keep an old copy of Frappe in memory. Jobs then blow up on:

- ``_()`` → User pickle → ``frappe.auth`` → ``get_default_app``
- ``frappe.get_all`` → Query Builder → ``frappe.boot`` →
  ``defer_enqueue_after_commit``

Patch missing names on the already-loaded modules, mark language resolved, and
prefer ``frappe.db.sql`` for scan/exists so the ORM import chain is never required.
"""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any

import frappe


def prepare_rq_job_language(*args, **kwargs) -> None:
	frappe.local.lang = getattr(frappe.local, "lang", None) or "en"
	job = getattr(frappe.local, "job", None)
	if job is not None:
		job.lang_resolved = True
	_patch_worker_import_gaps()
	_warm_query_builder()


def _patch_worker_import_gaps() -> None:
	import sys

	apps = sys.modules.get("frappe.apps")
	if apps is not None:
		if not hasattr(apps, "get_default_app"):
			apps.get_default_app = lambda: None
		if not hasattr(apps, "get_default_path"):
			apps.get_default_path = lambda: "/desk"

	jobs = sys.modules.get("frappe.utils.background_jobs")
	if jobs is not None and not hasattr(jobs, "defer_enqueue_after_commit"):
		jobs.defer_enqueue_after_commit = lambda: nullcontext()


def _warm_query_builder() -> None:
	try:
		import frappe.database.query  # noqa: F401
		import frappe.model.qb_query  # noqa: F401
	except ImportError:
		_patch_worker_import_gaps()
		try:
			import frappe.database.query  # noqa: F401
			import frappe.model.qb_query  # noqa: F401
		except ImportError:
			pass


def sql_all(doctype: str, fields: list[str]) -> list[Any]:
	quoted = ", ".join(f"`{field}`" for field in fields)
	rows = frappe.db.sql(f"select {quoted} from `tab{doctype}`", as_dict=True)
	return [frappe._dict(row) for row in rows]


def sql_exists(doctype: str, name: str) -> bool:
	if not name:
		return False
	return bool(
		frappe.db.sql(
			f"select name from `tab{doctype}` where name=%s limit 1",
			name,
		)
	)


def sql_get_value(doctype: str, name: str, field: str) -> Any:
	if not name:
		return None
	rows = frappe.db.sql(
		f"select `{field}` from `tab{doctype}` where name=%s limit 1",
		name,
	)
	return rows[0][0] if rows else None
