from jarvis.brain.llm import MockLLM


def _tool_calls_for(text: str):
    return MockLLM()._respond(text).tool_calls


def test_volume_tanglish():
    calls = _tool_calls_for("Volume 40 pannu")
    assert calls and calls[0]["name"] == "set_volume"
    assert calls[0]["arguments"] == {"level": 40}


def test_brightness_tanglish():
    calls = _tool_calls_for("brightness kammi pannu")
    assert calls and calls[0]["name"] == "set_brightness"
    assert calls[0]["arguments"] == {"level": 30}


def test_brightness_explicit():
    calls = _tool_calls_for("brightness 60 pannu")
    assert calls and calls[0]["name"] == "set_brightness"
    assert calls[0]["arguments"]["level"] == 60


def test_open_app_english():
    calls = _tool_calls_for("open chrome please")
    assert calls and calls[0]["name"] == "open_app"
    assert calls[0]["arguments"]["name"] == "chrome"


def test_time_query():
    calls = _tool_calls_for("ippudu time enna?")
    assert calls and calls[0]["name"] == "get_time"


def test_screenshot_tanglish():
    calls = _tool_calls_for("screenshot edu")
    assert calls and calls[0]["name"] == "take_screenshot"


def test_read_file():
    calls = _tool_calls_for("read the file C:\\Users\\me\\notes.txt")
    assert calls and calls[0]["name"] == "read_file"
    assert calls[0]["arguments"]["path"] == "C:\\Users\\me\\notes.txt"


def test_list_folder():
    calls = _tool_calls_for("list the files in C:\\Users\\me\\Downloads")
    assert calls and calls[0]["name"] == "list_folder"
    assert "Downloads" in calls[0]["arguments"]["path"]


def test_search_files():
    calls = _tool_calls_for("search for *.pdf in C:\\Users\\me\\Downloads")
    assert calls and calls[0]["name"] == "search_files"
    assert calls[0]["arguments"]["pattern"] == "*.pdf"
    assert "Downloads" in calls[0]["arguments"]["root"]


def test_system_status():
    calls = _tool_calls_for("what's the system status?")
    assert calls and calls[0]["name"] == "get_system_status"


def test_chat_fallback_has_no_tool_calls():
    result = MockLLM()._respond("tell me a joke boss")
    assert not result.tool_calls
    assert result.content


def test_youtube_opens_url():
    calls = _tool_calls_for("open youtube")
    assert calls and calls[0]["name"] == "open_url"
    assert "youtube.com" in calls[0]["arguments"]["url"]
