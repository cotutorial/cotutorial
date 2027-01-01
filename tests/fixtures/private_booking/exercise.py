# SPDX-License-Identifier: Apache-2.0
"""Fixed synthetic Fabless adapters for CoTutorial. Requires the local Fabless package."""

from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from app.booking import clinic
from app.booking.prescription_request import ClinicEvidence, RequestLab
from app.booking.private_intake import (
    NOTICE,
    Authorization,
    Draft,
    external_entry,
    telemetry,
)

from cotutorial.private_booking_sandbox import Observation


def probe():
    now = datetime.fromisoformat("2026-12-31T12:00:00+01:00")
    end = now + timedelta(days=1)
    draft = Draft("DEMO-Q23", "PRESCRIPTION_REVIEW_REQUEST", "QUICK", "site_a", "doc_a")
    grant = Authorization(
        draft.request_id,
        draft.purpose,
        draft.time_mode,
        draft.facility_id,
        draft.specialist_id,
        end,
        True,
        True,
        False,
        False,
        False,
    )
    profile = dict(
        schema="wellmanifest.registry/specialist/v1-draft",
        profile="HEALTH_PRIVATE",
        production_gate="HOLD",
        execution_authority=False,
        prescription_issue_authority=False,
        provider_verified=True,
        review_eligible=True,
        service=dict(
            facility_id="site_a",
            specialist_id="doc_a",
            age_groups=["ADULT", "CHILD"],
            modes=["ONLINE"],
            duration_minutes=30,
        ),
        checks={
            k: dict(
                status="VERIFIED",
                checked_at=now.isoformat(),
                expires_at=end.isoformat(),
            )
            for k in ("FACILITY", "PROFESSION", "QUALIFICATION", "PRESCRIBING")
        },
    )
    previews = [
        dict(profile=profile | dict(review_eligible=False)),
        {},
        dict(grant=replace(grant, minor=True)),
        dict(grant=replace(grant, minor=True, guardian_verified=True)),
        dict(alarm=True),
        dict(duplicate=True),
        dict(grant=replace(grant, revoked=True)),
        dict(clinic_interface=False),
        dict(grant=replace(grant, facility_id="site_b")),
        dict(grant=replace(grant, expires_at=now)),
    ]
    for index, change in enumerate(previews, 1):
        r = draft.preview(
            **(
                dict(grant=grant, profile=profile, now=now, clinic_interface=True)
                | change
            )
        )
        yield Observation(
            index,
            r.route,
            NOTICE,
            telemetry(),
            r.execution_authority,
            r.prescription_issue_authority,
            r.production_gate,
        )

    with TemporaryDirectory() as folder:
        visit = replace(draft, purpose="APPOINTMENT")
        slot = clinic.Block(
            start=now + timedelta(hours=1), end=now + timedelta(minutes=90)
        )
        access = clinic.Access(
            facility="site_a",
            specialist="doc_a",
            calendar="slots",
            dedicated=True,
            revoked=False,
            mode="ONLINE",
            valid_until=end,
            video_consent=True,
        )
        free = clinic.Availability(
            calendar="slots", observed=now, valid_until=end, windows=[slot], busy=[]
        )
        view = clinic.Clinic(Path(folder) / "synthetic.db").preview(
            visit,
            replace(grant, purpose=visit.purpose),
            profile,
            access,
            free,
            slot,
            now,
        )
        if view.recording is not False:
            raise ValueError("recording")
        yield Observation(
            11,
            view.state,
            NOTICE,
            telemetry(),
            view.execution_authority,
            visit.contract()["prescription_issue_authority"],
            view.production_gate,
        )

    for index, channel in enumerate(("SMS", "MMS"), 12):
        entry = external_entry(channel)
        if entry["media_accepted"] is not False or entry["public_candidates"] != ():
            raise ValueError("unsafe public entry")
        yield Observation(
            index,
            "REDIRECT" if channel == "SMS" else "MEDIA_REFUSED",
            entry["preview"],
            telemetry(),
            entry["execution_authority"],
            False,
            entry["production_gate"],
        )
    for index, field in enumerate(("drug", "image"), 14):
        try:
            Draft.from_portal(vars(draft) | {field: "DEMO"})
        except ValueError as exc:
            if "DEMO" in str(exc):
                raise ValueError("input echoed") from None
            yield Observation(
                index, "REJECTED", NOTICE, telemetry(), False, False, "HOLD"
            )
        else:
            raise ValueError("invalid input accepted")

    proof = ClinicEvidence(
        "DEMO-Q23", "site_a", "doc_a", "CLINIC_RECEIVED", now, end, True, False
    )
    for index, answer in enumerate(
        (
            "CLINIC_DECLINED",
            "CLINIC_REQUESTS_CONSULTATION",
            "STATUS_UNKNOWN",
            "CLINIC_ISSUED",
            "PAID",
        ),
        16,
    ):
        with closing(RequestLab()) as lab:

            def step(action, ev=None):
                r = lab.step(
                    draft,
                    grant,
                    profile,
                    now,
                    action,
                    clinic_interface=True,
                    evidence=ev,
                )
                if (
                    r.execution_authority is not False
                    or r.prescription_issue_authority is not False
                    or r.production_gate != "HOLD"
                    or r.public() != {"notice": NOTICE, "bus": telemetry()}
                ):
                    raise ValueError("unsafe intermediate result")
                return r

            if (
                step("confirm").route != "PATIENT_CONFIRMED"
                or step("send").route != "SENT_TO_AUTHORIZED_CLINIC"
                or step("observe", proof).route != "CLINIC_RECEIVED"
            ):
                raise ValueError("invalid flow")
            result = step(
                "observe",
                replace(
                    proof, status=answer, authorized_doctor=answer != "CLINIC_ISSUED"
                ),
            )
            if answer == "CLINIC_DECLINED":
                if result.route != answer:
                    raise ValueError("unexpected decision")
                result = step("send")
            if answer == "STATUS_UNKNOWN" and step("send").route != "NO_RETRY":
                raise ValueError("second send")
            public = result.public()
            yield Observation(
                index,
                result.route,
                public["notice"],
                public["bus"],
                result.execution_authority,
                result.prescription_issue_authority,
                result.production_gate,
            )
