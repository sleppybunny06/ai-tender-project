from datetime import datetime

from sqlalchemy import select

from app.models import ActivityLog, CompanyProfile
from app.tenders.schemas import IST

FULL = {
    "legal_name": "Example Infra Pvt Ltd",
    "registered_address": "12 Main Road, Ranchi 834001",
    "pan": "abcde1234f",
    "gstin": " 20abcde1234f1z5 ",
    "cin": "U45200JH2015PTC000000",
    "udyam": "UDYAM-JH-00-0000000",
    "year_of_incorporation": 2015,
    "signatory_name": "A. Kumar",
    "signatory_designation": "Director",
    "phone": "+91 90000 00000",
    "email": "bids@example.com",
    "bank_account_name": "Example Infra Pvt Ltd",
    "bank_account_number": "000011112222",
    "bank_ifsc": "sbin0001234",
    "bank_name_branch": "SBI, Main Road Ranchi",
    "turnover": [{"year": "2024-25", "amount_inr": "12500000.50"}, {"year": "2023-24", "amount_inr": 9800000}],
    "extras": {"EPF code": "JH/RNC/0000000", "ESI code": "00000000000000000"},
}


def error_fields(resp) -> set[str]:
    return {str(part) for err in resp.json()["detail"] for part in err["loc"]}


async def test_empty_profile_on_first_read(client, admin_user, auth_headers, session, company):
    r = await client.get("/company/profile", headers=auth_headers(admin_user))
    assert r.status_code == 200
    body = r.json()
    assert body["legal_name"] is None and body["pan"] is None
    assert body["turnover"] == [] and body["extras"] == {}
    assert await session.scalar(select(CompanyProfile).where(CompanyProfile.company_id == company.id)) is not None
    again = await client.get("/company/profile", headers=auth_headers(admin_user))
    assert again.json()["id"] == body["id"]


async def test_put_and_get_roundtrip_uppercases_ids(client, admin_user, auth_headers):
    h = auth_headers(admin_user)
    r = await client.put("/company/profile", headers=h, json=FULL)
    assert r.status_code == 200, r.text
    got = (await client.get("/company/profile", headers=h)).json()
    assert got["pan"] == "ABCDE1234F"
    assert got["gstin"] == "20ABCDE1234F1Z5"
    assert got["bank_ifsc"] == "SBIN0001234"
    assert got["turnover"] == [{"year": "2024-25", "amount_inr": "12500000.50"}, {"year": "2023-24", "amount_inr": "9800000"}]
    assert got["extras"] == FULL["extras"]
    assert got["email"] == "bids@example.com" and got["year_of_incorporation"] == 2015

    # PUT replaces: omitted fields are cleared, empty strings mean "not set"
    r = await client.put("/company/profile", headers=h, json={"legal_name": "Renamed Ltd", "pan": "", "email": ""})
    got = r.json()
    assert got["legal_name"] == "Renamed Ltd"
    assert got["pan"] is None and got["email"] is None and got["gstin"] is None and got["turnover"] == []


async def test_blank_strings_for_every_field_save_as_null(client, admin_user, auth_headers):
    """The profile form sends "" for every empty field; each must save as null, not error."""
    h = auth_headers(admin_user)
    text_fields = [k for k, v in FULL.items() if isinstance(v, str)]
    body = {**{k: "" for k in text_fields}, "year_of_incorporation": None, "turnover": [], "extras": {}}
    r = await client.put("/company/profile", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert all(r.json()[k] is None for k in text_fields)

    for field, limit in [("cin", 50), ("legal_name", 1000), ("registered_address", 2000)]:
        too_long = await client.put("/company/profile", headers=h, json={field: "x" * (limit + 1)})
        assert too_long.status_code == 422, field
        assert field in error_fields(too_long)
        assert (await client.put("/company/profile", headers=h, json={field: "x" * limit})).status_code == 200


async def test_invalid_pan_gstin_ifsc_422(client, admin_user, auth_headers):
    h = auth_headers(admin_user)
    r = await client.put(
        "/company/profile", headers=h,
        json={**FULL, "pan": "ABCD1234F", "gstin": "20ABCDE1234F1X5", "bank_ifsc": "SBIN1001234", "email": "not-an-email"},
    )
    assert r.status_code == 422
    assert {"pan", "gstin", "bank_ifsc", "email"} <= error_fields(r)


async def test_turnover_validation(client, admin_user, auth_headers):
    h = auth_headers(admin_user)
    this_year = datetime.now(IST).year
    bad_bodies = [
        {"turnover": [{"year": "2024", "amount_inr": "1"}]},
        {"turnover": [{"year": "2024-26", "amount_inr": "1"}]},
        {"turnover": [{"year": "2024-25", "amount_inr": "-1"}]},
        {"turnover": [{"year": "2024-25", "amount_inr": "abc"}]},
        {"turnover": [{"year": "2024-25", "amount_inr": "1"}, {"year": "2024-25", "amount_inr": "2"}]},
        {"turnover": [{"year": f"{y}-{(y + 1) % 100:02d}", "amount_inr": "1"} for y in range(2010, 2021)]},  # 11 years
        {"extras": {f"k{i}": "v" for i in range(51)}},
        {"extras": {"k" * 101: "v"}},
        {"year_of_incorporation": 1799},
        {"year_of_incorporation": this_year + 1},
    ]
    for body in bad_bodies:
        r = await client.put("/company/profile", headers=h, json=body)
        assert r.status_code == 422, body
    ok = await client.put(
        "/company/profile", headers=h,
        json={"turnover": [{"year": "1999-00", "amount_inr": "0"}], "year_of_incorporation": this_year},
    )
    assert ok.status_code == 200, ok.text


async def test_activity_lists_changed_fields_not_values(client, admin_user, auth_headers, session):
    h = auth_headers(admin_user)
    await client.put("/company/profile", headers=h, json=FULL)
    await client.put("/company/profile", headers=h, json={**FULL, "pan": "ZZZZZ9999Z"})
    logs = (
        await session.execute(
            select(ActivityLog).where(ActivityLog.action == "company.profile_updated").order_by(ActivityLog.created_at, ActivityLog.id)
        )
    ).scalars().all()
    details = [log.details for log in logs]
    assert any(d["fields"] == ["pan"] for d in details)
    assert all("pan" in d["fields"] for d in details)
    text = repr(details)
    assert "ZZZZZ9999Z" not in text and "ABCDE1234F" not in text and "000011112222" not in text

    before = len(logs)
    await client.put("/company/profile", headers=h, json={**FULL, "pan": "ZZZZZ9999Z"})  # no change
    after = (await session.execute(select(ActivityLog).where(ActivityLog.action == "company.profile_updated"))).scalars().all()
    assert len(after) == before


async def test_requires_login(client):
    assert (await client.get("/company/profile")).status_code == 401
    assert (await client.put("/company/profile", json=FULL)).status_code == 401


async def test_turnover_accepts_indian_number_formats(client, admin_user, auth_headers):
    h = auth_headers(admin_user)
    body = {"turnover": [
        {"year": "2024-25", "amount_inr": "1,25,00,000"},
        {"year": "2023-24", "amount_inr": "₹ 5,00,000.50"},
        {"year": "2022-23", "amount_inr": "Rs. 12,50,000/-"},
        {"year": "2021-22", "amount_inr": 750000},
    ]}
    r = await client.put("/company/profile", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert [t["amount_inr"] for t in r.json()["turnover"]] == ["12500000", "500000.50", "1250000", "750000"]
    bad = await client.put("/company/profile", headers=h, json={"turnover": [{"year": "2024-25", "amount_inr": "12 lakh"}]})
    assert bad.status_code == 422


# --- directors and experience ------------------------------------------------------------------

DIRECTOR = {"name": "A. Kumar", "designation": "Director", "din": "01234567", "pan": "ABCDE1234F", "address": "Ranchi", "share_percent": "60"}
WORK = {
    "client": "Jharkhand Urban Infrastructure Ltd", "work": "Supply and installation of CCTV", "order_no": "JUIDCO/2023/17",
    "order_date": "2023-04-10", "completion_date": "2024-03-31", "order_value_inr": "Rs. 1,20,00,000/-",
    "completed_value_inr": "1,18,50,000", "status": "completed",
}


async def test_put_profile_saves_directors_and_experience(client, admin_user, auth_headers):
    h = auth_headers(admin_user)
    r = await client.put("/company/profile", headers=h, json={"legal_name": "Demo Ltd", "directors": [DIRECTOR], "experience": [WORK]})
    assert r.status_code == 200, r.text
    got = (await client.get("/company/profile", headers=h)).json()
    assert got["directors"][0]["name"] == "A. Kumar" and got["directors"][0]["din"] == "01234567"
    work = got["experience"][0]
    assert work["client"] == WORK["client"] and work["completion_date"] == "2024-03-31"
    assert isinstance(work["id"], str) and len(work["id"]) >= 8
    # Saving again with the id keeps it
    again = await client.put("/company/profile", headers=h, json={"experience": [work]})
    assert again.json()["experience"][0]["id"] == work["id"]


async def test_put_without_the_lists_keeps_them(client, admin_user, auth_headers):
    """A client that doesn't send directors or past works (an older page) must not wipe them."""
    h = auth_headers(admin_user)
    await client.put("/company/profile", headers=h, json={"legal_name": "Demo Ltd", "directors": [DIRECTOR], "experience": [WORK]})
    r = await client.put("/company/profile", headers=h, json={"legal_name": "Demo Ltd", "pan": "AAPFU0939F"})
    assert r.status_code == 200, r.text
    assert [d["name"] for d in r.json()["directors"]] == ["A. Kumar"] and len(r.json()["experience"]) == 1
    cleared = await client.put("/company/profile", headers=h, json={"legal_name": "Demo Ltd", "directors": []})
    assert cleared.json()["directors"] == [] and len(cleared.json()["experience"]) == 1


async def test_experience_amounts_are_cleaned(client, admin_user, auth_headers):
    h = auth_headers(admin_user)
    r = await client.put("/company/profile", headers=h, json={"experience": [WORK]})
    work = r.json()["experience"][0]
    assert work["order_value_inr"] == "12000000" and work["completed_value_inr"] == "11850000"


async def test_director_needs_a_name(client, admin_user, auth_headers):
    r = await client.put("/company/profile", headers=auth_headers(admin_user), json={"directors": [{**DIRECTOR, "name": " "}]})
    assert r.status_code == 422


async def test_experience_limit(client, admin_user, auth_headers):
    r = await client.put("/company/profile", headers=auth_headers(admin_user), json={"experience": [WORK] * 201})
    assert r.status_code == 422
