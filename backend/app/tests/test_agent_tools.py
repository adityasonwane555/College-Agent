import pytest
from app.agent.tool_registry import execute_tool, TOOL_FUNCTIONS
from app.agent.orchestrator import session_manager, orchestrator
from app.database.seed import seed_database
from app.documents.ingestion import ingest_sample_documents
from app.config import DATA_DIR


@pytest.fixture(autouse=True)
def setup_test_data():
    seed_database()
    sample_docs_dir = DATA_DIR / "sample_documents"
    ingest_sample_documents(sample_docs_dir)


@pytest.mark.asyncio
async def test_tool_execution_registered():
    # Test existing registered tool
    res = await execute_tool("get_department", {"name": "Computer"})
    assert "Computer Engineering" in res
    assert "Floor" in res

    # Test unknown tool handling
    unknown_res = await execute_tool("non_existent_tool", {})
    assert "not registered" in unknown_res


@pytest.mark.asyncio
async def test_missing_college_information_handling():
    res = await execute_tool("get_faculty", {"name": "NonExistentProfessorXYZ"})
    assert "No faculty member matching" in res


@pytest.mark.asyncio
async def test_document_search_citations():
    res = await execute_tool("search_college_documents", {"query": "admission eligibility marks"})
    assert isinstance(res, dict)
    assert res["status"] == "found"
    assert len(res["citations"]) > 0
    citation = res["citations"][0]
    assert len(citation["source"]) > 0
    assert citation["page"] >= 1
    assert len(citation["snippet"]) > 0


def test_session_isolation():
    session_manager.reset_session("session_user_A")
    session_manager.reset_session("session_user_B")

    session_manager.add_message("session_user_A", {"role": "user", "content": "My secret key is ALPHA123"})
    session_manager.add_message("session_user_B", {"role": "user", "content": "Hello Buddy"})

    history_A = session_manager.get_history("session_user_A")
    history_B = session_manager.get_history("session_user_B")

    # Verify session A contains ALPHA123, but session B does not
    assert any("ALPHA123" in m.get("content", "") for m in history_A)
    assert not any("ALPHA123" in m.get("content", "") for m in history_B)


@pytest.mark.asyncio
async def test_orchestrator_run_with_tools():
    # Test orchestrator running with simulated reception agent
    res = await orchestrator.run(
        user_message="Where is the Computer Science department and who is the HOD?",
        session_id="test_orchestrator_sess"
    )
    assert res["response"] is not None
    assert "Computer" in res["response"] or "Rama" in res["response"]
    assert res["tool_iterations"] <= 5


def test_tool_registry_introspection_helpers():
    from backend.app.agent.tool_registry import (
        is_tool_registered,
        is_coroutine_tool,
        get_tool_parameter_names,
    )
    from backend.app.tools.college_tools import is_college_tool

    assert is_tool_registered("search_faq") is True
    assert is_tool_registered("non_existent_tool_xyz") is False
    assert is_coroutine_tool("search_internet") is True
    assert is_coroutine_tool("get_room") is False
    assert "query" in get_tool_parameter_names("search_faq")
    assert is_college_tool("get_department") is True
    assert is_college_tool("search_internet") is False



def test_validate_tool_arguments_missing_required():
    from app.agent.tool_registry import validate_tool_arguments
    ok, err = validate_tool_arguments("search_faq", {})
    assert ok is False
    assert "query" in err


def test_validate_tool_arguments_valid():
    from app.agent.tool_registry import validate_tool_arguments
    ok, err = validate_tool_arguments("search_faq", {"query": "hostel"})
    assert ok is True
    assert err is None


def test_orchestrator_is_session_active_missing():
    from app.agent.orchestrator import is_session_active
    assert is_session_active("") is False
    assert is_session_active("non_existent_session_999") is False


def test_college_get_all_tool_names():
    from app.tools.college_tools import get_all_tool_names
    names = get_all_tool_names()
    assert "search_faq" in names
    assert "get_department" in names
    assert "get_faculty" in names


def test_get_available_tools_sorted():
    from app.agent.tool_registry import get_available_tools
    tools = get_available_tools()
    assert tools == sorted(tools)
    assert len(tools) >= 8


def test_is_college_tool_empty():
    from app.tools.college_tools import is_college_tool
    assert is_college_tool("") is False
    assert is_college_tool("unknown") is False


def test_is_coroutine_tool_unknown():
    from app.agent.tool_registry import is_coroutine_tool
    assert is_coroutine_tool("nope") is False


def test_get_tool_parameter_names_unknown():
    from app.agent.tool_registry import get_tool_parameter_names
    assert get_tool_parameter_names("nope") == []


def test_get_tool_schema_missing():
    from app.agent.tool_registry import get_tool_schema
    assert get_tool_schema("does_not_exist_tool") is None


def test_orchestrator_status_keys():
    status = orchestrator.get_status()
    assert "active_sessions" in status
    assert "max_history_per_session" in status


def test_orchestrator_active_session_count():
    from app.agent.orchestrator import get_active_session_count
    assert get_active_session_count() >= 0
