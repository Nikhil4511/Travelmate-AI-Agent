from components.pdf_button import file_name
from services.pdf import build_trip_pdf, clean
from services.plan_source import SamplePlanSource


def _plan():
    plan = SamplePlanSource().plan_for("x")
    plan["request"].update(origin="Delhi", destination="Goa", currency="INR")
    plan["flights"]["travel_class"] = "business"
    plan["flights"]["trip_type"], plan["flights"]["travellers"] = "round_trip", 2
    return plan


def test_pdf_is_a_real_pdf_with_the_trip_in_it() -> None:
    data = build_trip_pdf(_plan(), "Delhi to Goa")
    assert data.startswith(b"%PDF-") and len(data) > 2000
    assert b"/Page" in data


def test_pdf_survives_a_plan_with_missing_sections() -> None:
    data = build_trip_pdf({"request": {"origin": "Kanpur", "destination": "Goa"}})
    assert data.startswith(b"%PDF-")


def test_text_is_reduced_to_what_the_builtin_font_can_print() -> None:
    assert clean("₹5,000 · Goa — नमस्ते") .startswith("Rs 5,000 - Goa - ")
    assert file_name("Delhi to Goa / Dec '26") == "travelmate-Delhi-to-Goa-Dec-26.pdf"
    assert file_name("!!!") == "travelmate-trip.pdf"
