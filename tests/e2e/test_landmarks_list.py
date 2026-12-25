"""„Liste leeren“: die erzeugten Landmarken auf einmal verwerfen, Bibliothek und X-Plane bleiben."""


def test_clear_the_list(app, ui):                                       # W7
    ui.make_landmarks(3)
    ui.step("lm-view")
    ui.click("#lm-clear")
    assert ui.dialog() == ("Liste leeren?\n3 erzeugte Landmarken werden aus dieser Liste entfernt."
                           "In Bibliothek und X-Plane ändert sich nichts.")
    assert ui.dialog_buttons() == ["Abbrechen", "Liste leeren"]
    ui.answer("Liste leeren")
    ui.idle()
    assert ui.made() == 0 and ui.page.locator("#lm-clear").is_disabled()


def test_one_landmark_is_named_in_the_singular(ui):
    ui.make_landmarks(1)
    ui.step("lm-view")
    ui.click("#lm-clear")
    assert "1 erzeugte Landmarke wird aus dieser Liste entfernt." in ui.dialog()
    ui.answer("Abbrechen")


def test_drafts_are_named_before_they_go(app, ui):
    ui.make_landmarks(2)
    ui.edit_landmark(0)
    ui.step("lm-view")
    drafts = app.library()
    ui.click("#lm-clear")
    assert "1 davon hast du geändert, diese Änderung geht verloren." in ui.dialog()
    ui.answer("Liste leeren")
    ui.idle()
    assert ui.made() == 0 and app.library() != drafts                  # das gemerkte Modell ist gelöscht


def test_cancel_keeps_the_list(app, ui):                                # W7
    ui.make_landmarks(2)
    ui.edit_landmark(0)
    ui.step("lm-view")
    before = app.library()
    ui.click("#lm-clear")
    ui.answer("Abbrechen")
    ui.idle()
    assert ui.made() == 2 and app.library() == before


def test_library_and_xplane_keep_their_landmarks(app, ui):
    ui.make_landmarks(2)
    ui.commit_landmarks()
    before = app.library(), app.packs(), app.xplane_tree()
    ui.make_landmarks(1, first=2)
    ui.step("lm-view")
    ui.click("#lm-clear")
    ui.answer("Liste leeren")
    ui.idle()
    assert ui.made() == 0 and (app.library(), app.packs(), app.xplane_tree()) == before


def test_list_stays_empty_after_reload(ui):
    ui.make_landmarks(2)
    ui.step("lm-view")
    ui.click("#lm-clear")
    ui.answer("Liste leeren")
    ui.idle()
    ui.page.reload()
    ui.idle()
    ui.area("landmarks")
    ui.step("lm-view")
    assert ui.made() == 0 and ui.page.locator("#lm-clear").is_disabled()
