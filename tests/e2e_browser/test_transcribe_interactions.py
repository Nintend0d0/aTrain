"""Real-browser interaction smokes for the transcribe page.

Sister to `test_pages_render.py` (pure render/presence). These drive
actual clicks and assert reactive JS-side state - visibility toggles
and dialog open/close - that the in-process NiceGUI User fixture
can't observe (it inspects Python-side element state, not the DOM
Quasar produces).
"""

import shutil
from pathlib import Path

from playwright.sync_api import Page, expect


def test_speaker_detection_toggle_reveals_speaker_count(atrain_server: str, page: Page) -> None:
    """Speaker-count column is bound to the `speaker_detection` flag
    (speaker_count.py::input_speaker_count → bind_visibility). Toggling
    the switch must show/hide the column in the actual DOM."""
    page.goto(atrain_server)
    speaker_count = page.get_by_text("Number of Speakers")
    expect(speaker_count).to_be_hidden()

    # Two "Speaker Detection" strings render (section header + switch label).
    # The switch label is the second occurrence; .last targets it.
    switch_label = page.get_by_text("Speaker Detection").last
    switch_label.click()
    expect(speaker_count).to_be_visible()

    switch_label.click()
    expect(speaker_count).to_be_hidden()


def test_advanced_settings_button_opens_dialog(atrain_server: str, page: Page) -> None:
    """The Advanced Settings dialog is embedded closed on the transcribe
    page and re-created on button click. `GPU acceleration` lives only
    inside the dialog, so its visibility is a clean proxy for open-state."""
    page.goto(atrain_server)
    gpu_label = page.get_by_text("GPU acceleration").last
    expect(gpu_label).to_be_hidden()

    page.get_by_role("button", name="Advanced Settings").click()
    expect(gpu_label).to_be_visible()


def test_select_file_button_opens_file_chooser(atrain_server: str, page: Page) -> None:
    """WebKit (Safari) opens a file dialog only while it handles the user's
    click. Opening it after a round trip through the server is ignored
    silently, so the button must open the chooser in the browser.

    Playwright opens the chooser either way, so the test records which event
    the page is handling when the file input is clicked."""
    page.add_init_script(
        """
        const click = HTMLInputElement.prototype.click;
        HTMLInputElement.prototype.click = function () {
            if (this.type === "file") {
                window.__fileInputClickedDuring = window.event && window.event.isTrusted ? window.event.type : null;
            }
            return click.call(this);
        };
        """
    )
    page.goto(atrain_server)
    expect(page.get_by_role("button", name="Select File")).to_be_visible(timeout=60_000)
    with page.expect_file_chooser(timeout=5000) as chooser:
        page.get_by_role("button", name="Select File").click()
    assert page.evaluate("window.__fileInputClickedDuring") == "click"

    # Picking again replaces the queued file, so the chooser must open again.
    chooser.value.set_files(files=[{"name": "a.wav", "mimeType": "audio/wav", "buffer": b"\0"}])
    page.evaluate("window.__fileInputClickedDuring = undefined")
    with page.expect_file_chooser(timeout=5000):
        page.get_by_role("button", name="1 File Added").click()
    assert page.evaluate("window.__fileInputClickedDuring") == "click"


def test_error_dialog_buttons_stay_in_the_window(
    atrain_server: str, atrain_user_dir: Path, page: Page, tmp_path: Path
) -> None:
    """With "Show Traceback" open, Exit and Copy Error stay in the window (#394
    item 4). tests/ui/test_error_dialog.py checks the classes; only a browser
    shows where the buttons end up. A window of 500 px is too short for the
    whole dialog, so without the fix the buttons sit below its edge."""
    transcripts = atrain_user_dir / "transcriptions"
    before = set(transcripts.glob("*"))
    empty = tmp_path / "empty.mp3"
    empty.touch()
    page.set_viewport_size({"width": 1280, "height": 500})
    page.goto(atrain_server)
    try:
        page.locator("input[type=file]").set_input_files(empty)
        page.get_by_role("button", name="Start").click()
        expect(page.get_by_text("We encountered an error!")).to_be_visible(timeout=120_000)

        page.get_by_text("Show Traceback").click()
        # Quasar animates the opening with an inline height; it is cleared once
        # open. Checked any earlier, the buttons are still where the closed
        # dialog had them.
        content = page.locator(".q-dialog .q-expansion-item__content")
        expect(content).to_have_attribute("style", "")
        for name in ("Exit", "Copy Error"):
            expect(page.get_by_role("button", name=name)).to_be_in_viewport()
    finally:
        # A failed run keeps its folder; the server and folder are shared with
        # the other tests, and test_stop expects no leftovers.
        for folder in set(transcripts.glob("*")) - before:
            shutil.rmtree(folder, ignore_errors=True)
