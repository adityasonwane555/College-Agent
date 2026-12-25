import pytest
from app.database.repository import DatabaseRepository
from app.database.models import FAQModel, DepartmentModel, RoomModel
from app.tools.college_tools import (
    search_faq, get_department, get_room, get_faculty, get_college_hours
)


def test_database_initialization(tmp_path):
    test_db = str(tmp_path / "test_buddy.db")
    repo = DatabaseRepository(test_db)
    assert repo is not None
    # Verify tables created
    with repo.get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [row["name"] for row in cursor.fetchall()]
        assert "faqs" in tables
        assert "departments" in tables
        assert "rooms" in tables
        assert "faculty" in tables
        assert "document_chunks" in tables


def test_faq_retrieval(tmp_path):
    test_db = str(tmp_path / "test_buddy.db")
    repo = DatabaseRepository(test_db)
    faq_id = repo.add_faq(FAQModel(
        question="Where is the library located?",
        answer="Central Library is in Building 3, 1st Floor.",
        category="Facilities"
    ))
    assert faq_id > 0
    results = repo.search_faq("library")
    assert len(results) == 1
    assert "Central Library" in results[0]["answer"]


def test_department_lookup_and_missing_info(tmp_path):
    test_db = str(tmp_path / "test_buddy.db")
    repo = DatabaseRepository(test_db)
    repo.add_department(DepartmentModel(
        name="Aerospace Engineering",
        code="AERO",
        block="Aero Block",
        floor="Ground Floor",
        hod="Dr. Vikram",
        contact_email="aero@college.edu",
        description="Aviation and aerodynamics."
    ))

    # Existing department
    dept = repo.get_department("Aerospace")
    assert dept is not None
    assert dept["code"] == "AERO"

    # Missing department
    missing = repo.get_department("Astrophysics Nonexistent")
    assert missing is None


def test_database_model_and_seed_helpers(tmp_path):
    from backend.app.database.models import (
        is_supported_entity_type,
        is_valid_priority,
        format_announcement_banner,
        AnnouncementModel,
    )
    from backend.app.database.seed import get_seed_entity_counts

    assert is_supported_entity_type("faculty") is True
    assert is_supported_entity_type("unknown_table") is False
    assert is_valid_priority("Urgent") is True
    assert is_valid_priority("InvalidTier") is False

    ann = AnnouncementModel(
        title="Exam Schedule Released",
        content="Timetables posted.",
        date_posted="2026-12-09",
        priority="High",
    )
    assert "[HIGH] Exam Schedule Released" in format_announcement_banner(ann)

    test_db = str(tmp_path / "stats_test.db")
    r = DatabaseRepository(test_db)
    assert r.get_total_knowledge_records() >= 0
    assert isinstance(get_seed_entity_counts(), dict)



def test_format_citation_reference_truncation():
    from app.database.models import CitationModel, format_citation_reference
    long_text = "A" * 150
    cit = CitationModel(source="Doc.pdf", snippet=long_text)
    formatted = format_citation_reference(cit)
    assert formatted.endswith("...")


def test_is_database_seeded_bool():
    from app.database.seed import is_database_seeded
    assert isinstance(is_database_seeded(), bool)


def test_is_valid_priority_case():
    from app.database.models import is_valid_priority
    assert is_valid_priority("normal") is True
    assert is_valid_priority("HIGH") is True
    assert is_valid_priority("") is False


def test_repository_get_database_stats_keys(tmp_path):
    r = DatabaseRepository(str(tmp_path / "stats_keys.db"))
    stats = r.get_database_stats()
    assert "faqs" in stats
    assert "departments" in stats
    assert "documents" in stats


def test_format_citation_reference_full():
    from app.database.models import CitationModel, format_citation_reference
    cit = CitationModel(source="Handbook.pdf", page=7, section="Fees", snippet="Fee payment rules.")
    formatted = format_citation_reference(cit)
    assert "Handbook.pdf" in formatted
    assert "p. 7" in formatted
    assert "Fees" in formatted


def test_system_metric_model_defaults():
    from app.database.models import SystemMetricModel
    m = SystemMetricModel(metric_name="latency_ms", metric_value=42.5)
    assert m.category == "performance"
    assert m.unit == ""


def test_announcement_model_default_priority():
    from app.database.models import AnnouncementModel
    a = AnnouncementModel(title="T", content="C", date_posted="2026-12-16")
    assert a.priority == "Normal"


def test_document_metadata_model_defaults():
    from app.database.models import DocumentMetadataModel
    dm = DocumentMetadataModel(
        filename="a.pdf", title="A", total_pages=1, uploaded_at="2026-12-16", chunk_count=1
    )
    assert dm.status == "approved"
    assert dm.version == 1
