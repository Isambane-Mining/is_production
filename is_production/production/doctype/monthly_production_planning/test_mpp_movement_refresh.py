from unittest import TestCase
from unittest.mock import patch

from is_production import hooks
from is_production.production.doctype.monthly_production_planning import (
    monthly_production_planning as planning,
)


class TestMPPMovementRefresh(TestCase):
    def test_submit_and_cancel_register_same_refresh_handler(self):
        events = hooks.doc_events.get("Asset Movement", {})
        handler = (
            "is_production.production.doctype.monthly_production_planning."
            "monthly_production_planning.queue_mpp_machine_refresh_after_movement"
        )
        for event in ("on_submit", "on_cancel"):
            self.assertEqual(events.get(event), handler)

    def test_movement_queues_existing_all_active_plans_worker_after_commit(self):
        for event in ("on_submit", "on_cancel"):
            with self.subTest(event=event), patch.object(planning.frappe, "enqueue") as enqueue:
                planning.queue_mpp_machine_refresh_after_movement(None, event)
                enqueue.assert_called_once_with(
                    "is_production.production.doctype.monthly_production_planning."
                    "monthly_production_planning.refresh_all_active_mpp_machines",
                    queue="short",
                    timeout=30 * 60,
                    enqueue_after_commit=True,
                )
