import importlib.util
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

root = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("atelier", root / "atelier.py")
atelier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(atelier)


def test_optional_metadata_route():
    registered = {}
    routes = SimpleNamespace(post=lambda path: pytest.fail(path))
    atelier.register_routes(routes)
    routes.get = lambda path: lambda handler: registered.update({path: handler})
    atelier.register_routes(routes)
    assert registered == {"/lorareader/v1/atelier/metadata": atelier.metadata}


def example():
    return {
        "rows": [
            {
                "row_id": "b",
                "name": "Banxia",
                "enabled": True,
                "strength_model": 0.8,
                "strength_clip": 0.7,
                "trigger_words": "banxia, silver hair",
                "costume": {"name": "rain", "prompt": "silver hair, teal raincoat"},
            },
            {
                "row_id": "s",
                "name": "Rain",
                "locked": True,
                "enabled": True,
                "strength_model": 0.45,
                "strength_clip": 0.45,
                "trigger_words": ["watercolor"],
            },
        ],
        "scene": "station platform, looking back",
        "negative": "low contrast, blurred eyes",
    }


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("both", ["banxia", "silver hair", "teal raincoat"]),
        ("core_only", ["banxia", "silver hair"]),
        ("costume_only", ["silver hair", "teal raincoat"]),
        ("manual", []),
    ],
)
def test_sources(mode, expected):
    doc = example()
    row = doc["rows"][0]
    row["trigger_mode"] = mode
    terms = atelier.sources(doc)
    assert list(terms) == [*expected, "watercolor"]
    if mode == "both":
        assert terms["silver hair"] == [("b", "core_only"), ("b", "costume_only")]
    row.update(strength_model=0, strength_clip=0)
    assert list(atelier.sources(doc)) == ["watercolor"]
    row.update(enabled=False, strength_clip=1)
    assert list(atelier.sources(doc)) == ["watercolor"]
    doc["preserve_original_prompt"] = True
    assert atelier.sources(doc) == {}


def test_words():
    assert atelier.words("red scarf，(red scarf:1.2), [a,b], {x,y}\nhi\\,you") == [
        "red scarf",
        "(red scarf:1.2)",
        "[a,b]",
        "{x,y}",
        r"hi\,you",
    ]
    assert atelier.words([" one,two ", None, 5]) == ["one,two"]
    assert atelier.copy_terms({"prompt": "a, b, c, A_outfit2"}, "a", ["c"]) == [
        ("a", False),
        ("b", True),
        ("c", False),
        ("A_outfit2", False),
    ]


def test_sidecar(tmp_path):
    path = tmp_path / "x.json"
    path.write_text('{"activation_text":""}')
    link = tmp_path / "link.json"
    link.symlink_to(path)
    assert atelier._read(link) == {}
    assert atelier._read(path) == {"activation_text": ""}
    path.write_bytes(b" " * 1048577)
    assert atelier._read(path) == {}


@pytest.mark.skipif(not shutil.which("node"), reason="Node required for browser state")
def test_browser_projection():
    script = r"""
import assert from 'node:assert/strict'
import {appendLegacy, splitScene, toggle, words, resolve, choices, wear, gesture, wheelSteps, costumes, cover, notes} from './web/lib/atelier.mjs'
const d=JSON.parse(process.argv[1]), [row,locked]=d.rows
const old=structuredClone(d)
assert.deepEqual(words('red scarf，(red scarf:1.2), [a,b], {x,y}\nhi\\,you'),['red scarf','(red scarf:1.2)','[a,b]','{x,y}','hi\\,you'])
assert.deepEqual(words([' one,two ',null,5]),['one,two'])
assert.equal(resolve(d).positive,'banxia, silver hair, teal raincoat, watercolor, station platform, looking back')
const same=resolve(d).terms.get('silver hair')
assert.equal(same.length,2)
toggle(d,same[1])
assert.equal(resolve(d).terms.get('silver hair').length,1)
toggle(d,d.excluded_terms[0])
assert.equal(resolve(d).terms.get('silver hair').length,2)
const scene="  mist,  (orchard:1.2)  "
const split=(original_positive,scene,...indexes)=>splitScene({original_positive,scene},new Set(indexes))
assert.equal(split("old, hero",scene),"old, hero, "+scene)
assert.equal(split("old, hero",scene,1),"old, "+scene)
assert.equal(split("old, hero","old, hero"),"old, hero")
assert.equal(split("old, hero","old, hero",1),"old")
assert.equal(split("hero",scene,0),scene)
const reopen=d=>JSON.parse(JSON.stringify(d))
const legacy={original_positive:"garden",scene:"garden"}
appendLegacy(legacy,["wool"])
assert.equal(splitScene(reopen(legacy),new Set([1])),"garden")
const twice=reopen(legacy)
appendLegacy(twice,["coat"])
assert.equal(splitScene(reopen(twice),new Set([1,2])),"garden")
assert.equal(splitScene(reopen(twice),new Set([2])),"garden, wool")
twice.scene="orchard"
assert.equal(splitScene(twice,new Set([1,2])),"garden, orchard")
const independent={original_positive:"garden",scene:"garden, wool"}
appendLegacy(independent,["wool"])
assert.equal(splitScene(reopen(independent),new Set([1])),"garden, garden, wool")
const [rain]=costumes([{name:"rain",prompt:"coat, alias, curls, blue eyes, pin",identity_words:["alias"],hair_words:["curls"],eye_words:["blue eyes"],marked:{custom:["pin"]}}])
wear(d,row,rain,"both")
const reopened=JSON.parse(JSON.stringify(row.costume))
for(const card of [rain,reopened]){
  assert.deepEqual(choices(card,[]).filter(x=>x.selected).map(x=>x.term),["coat"])
}
const winter={name:'winter',prompt:'red beanie, (dark green jacket:1.1)'}
wear(d,row,winter,'both')
wear(d,locked,winter,'both')
assert.deepEqual(locked,old.rows[1])
assert.equal(resolve(d).positive,'banxia, silver hair, red beanie, (dark green jacket:1.1), watercolor, station platform, looking back')
assert.equal(resolve(d).negative,'low contrast, blurred eyes')
d.scene=' teal raincoat,  '
assert.ok(resolve(d,'x').positive.endsWith(',  teal raincoat,  , x'))
const copy={name:'dress',prompt:'a, b, c, A_outfit2',marked:['c']}
const selected=choices(copy,'a').filter(x=>x.selected).map(x=>x.term)
assert.deepEqual(selected,['b'])
wear(d,row,copy,'both','other',selected)
copy.prompt=''
assert.deepEqual(row.copied_costume.prompt,['b'])
assert.equal(d.rows.length,2)
d.preserve_original_prompt=true
d.original_positive='   old, old  '
assert.equal(resolve(d,'external').positive,'   old, old  , external')
assert.equal(resolve(d,'','out').negative,'low contrast, blurred eyes, out')
assert.deepEqual([52,-52,53,-53,0].map(x=>gesture(x,0)),[null,null,'costume_only','both',null])
assert.equal(gesture(70,71),null)
const wheel=wheelSteps()
assert.deepEqual([wheel(20,0),wheel(12,100),wheel(-24,120),wheel(8,130),wheel(24,290),wheel(8,291)],[0,1,0,0,0,1])
const cards=costumes([{}, {name:'default',prompt:'core'}, {...winter,previews:['missing','right']}, {...winter,previews:[null,'right'],main_preview_index:1}])
assert.equal(cards.length,2)
assert.equal(cover(cards[0].ref,['right']),-1)
assert.equal(cover(cards[1].ref,['right']),0)
assert.equal(cover('/preview?file=a+b',['a+b','a b']),-1)
assert.equal(cover('/preview?file=a+b',['a+b']),0)
assert.deepEqual(notes('a：one\nb:two\n# c\nthree\n\nfour').map(x=>x.prompt),['one','two','three','four'])
console.log(JSON.stringify(old))
"""
    output = subprocess.check_output(
        ["node", "--input-type=module", "-e", script, json.dumps(example())], cwd=root
    )
    assert json.loads(output) == example()


def test_order_and_cover_identity():
    rain = {
        "name": "dress",
        "prompt": "rain",
        "previews": [None, "ok"],
        "main_preview_index": 1,
    }
    snow = {"name": "dress", "prompt": "snow", "previews": ["missing", "ok"]}
    cards = atelier.costume_cards(
        [None, {"name": "default", "prompt": "core"}, rain, snow]
    )
    assert [(c["index"], c["ref"]) for c in cards] == [(2, "ok"), (3, "missing")]
    assert atelier.costume_cards([snow, rain])[0]["prompt"] == "snow"
    assert atelier.costume_cards([{}, {"name": "", "prompt": "hat"}]) == []


def test_combined_markings():
    [card] = atelier.costume_cards(
        [
            {
                "name": "Rain",
                "prompt": "coat, alias, curls, blue eyes, pin",
                "identity_words": ["alias"],
                "hair_words": ["curls"],
                "eye_words": ["blue eyes"],
                "marked": {"custom": ["pin"]},
            }
        ]
    )
    assert [
        term for term, on in atelier.copy_terms(card, [], card["marked"]) if on
    ] == ["coat"]


def check_dialog(page, case):
    """Use the real dialog and keyboard with synthetic host events."""
    mode = "costume" if case == "replace" else case
    draft = example()
    row = draft["rows"][0]
    row["role"] = "character"
    row["costume"]["name"] = "雨衣"
    row["costumes"] = [row["costume"], {"name": "冬装", "prompt": "red beanie"}]
    page.evaluate(
        """([draft, mode]) => {
        window.saved = null
        window.dispatchEvent(new CustomEvent('lorareader:open-atelier', {
            cancelable: true,
            detail: {draft, mode, rowId:'b', apply: next => window.saved = next,
                models:[{name:'Banxia'}, {name:'Mira', words:'mira',
                    costumeOptions:[{name:'礼服',prompt:'black dress, blue eyes',eye_words:['blue eyes']}]}]}
        }))
    }""",
        [draft, mode],
    )
    dialog = page.locator("dialog.lr-atelier").first
    fan = dialog.locator(".fan button")
    if case in ("drawer", "costume"):
        fan.nth(1).hover()
        page.mouse.wheel(0, 32)
        dialog.locator(".caption").filter(has_text="冬装").wait_for()
        assert fan.nth(2).evaluate("b => document.activeElement === b")
        page.keyboard.press("Enter")
        assert "冬装" in dialog.locator(".member").first.inner_text()
        assert "teal raincoat" in dialog.locator(".delta div").first.inner_text()
        assert "red beanie" in dialog.locator(".delta div").nth(1).inner_text()
    else:
        dialog.locator("header select").select_option("Mira")
        keep = dialog.get_by_text("保留原衣装描述", exact=True)
        sheet = dialog.locator(".sheet")
        keep.click()
        assert "第 1 行由 Banxia 换为 Mira，沿用勾选的雨衣词" in sheet.inner_text()
        sheet.get_by_text("取消").click()
        assert "Banxia" in dialog.locator(".member").first.inner_text()
        assert dialog.locator("footer .primary").is_disabled()
        fan.nth(1).click()
        page.keyboard.press("Escape")
        dialog.get_by_text("复制描述到当前角色", exact=True).click()
        assert sheet.get_by_text("确认复制").is_visible()
        assert not sheet.get_by_label("blue eyes", exact=True).is_checked()
        sheet.get_by_text("取消").click()
        keep.click()
        sheet.get_by_text("确认换人").click()
        assert "Banxia" in dialog.locator(".delta div").first.inner_text()
        assert "Mira" in dialog.locator(".delta div").nth(1).inner_text()
    dialog.locator("footer .primary").click()
    saved = page.evaluate("saved.rows")
    assert saved[1] == draft["rows"][1]
    assert saved[0]["row_id"] == "b"
    if case == "replace":
        assert saved[0]["name"] == "Mira"
        assert saved[0]["copied_costume"]["prompt"] == ["teal raincoat"]
    else:
        assert saved[0]["costume"]["name"] == "冬装"


def check_gallery_text(page, case):
    draft = example()
    if case == "mode":
        draft.update(
            prompt_mode="legacy",
            preserve_original_prompt=True,
            original_positive=draft["scene"],
        )
    page.evaluate(
        """draft=>{
        window.saved=null
        window.dispatchEvent(new CustomEvent("lorareader:open-library", {
            cancelable:true, detail:{draft, mode:"replace",rowId:"b",apply:next=>window.saved=next}
        }))
    }""",
        draft,
    )
    apply = page.locator("#apply")
    dialog = page.locator("dialog.lr-atelier")

    def open_atelier():
        page.get_by_text("试衣间", exact=True).click()
        dialog.locator(".fan button").first.wait_for()

    open_atelier()
    assert apply.is_disabled()
    assert dialog.locator("footer .primary").is_disabled()
    dialog.locator("footer").get_by_text("取消").click()
    assert apply.is_disabled()
    open_atelier()
    if case == "mode":
        dialog.get_by_text("拆分为分层配方").click()
        dialog.get_by_text("确认拆分").click()
    else:
        dialog.locator("summary").filter(has_text="查看全部出处").click()
        dialog.get_by_text("复制到手写区", exact=True).first.click()
    dialog.get_by_text("更新图库草稿").click()
    assert apply.is_enabled()
    assert page.evaluate("saved") is None
    if case == "cancel":
        page.locator("#cancel").click()
        assert page.evaluate("saved") is None
        return
    apply.click()
    apply.wait_for(state="detached")
    saved = page.evaluate("saved")
    assert saved["rows"] == draft["rows"]
    if case == "mode":
        assert saved["scene"] == draft["scene"]
        assert (
            not saved["preserve_original_prompt"] and saved["prompt_mode"] == "separate"
        )
    else:
        assert saved["scene"] == draft["scene"] + ", banxia"


if __name__ == "__main__":
    # uv run --with playwright ComfyUI-LoraReader/tests/test_atelier.py
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(3000)
        page.route("**/*", lambda route: route.abort())
        page.route(
            "http://atelier.test/",
            lambda route: route.fulfill(content_type="text/html", body="<body></body>"),
        )
        page.route(
            "**/scripts/api.js",
            lambda route: route.fulfill(
                content_type="text/javascript",
                body="""export const api={fetchApi:async url=>Response.json(
                url.endsWith("/gallery/models") ? ["Banxia","Rain"].map(name=>({name,key:name,images:0})) : {}
                )}""",
            ),
        )
        for file in (
            "atelier.js",
            "atelier.css",
            "lib/atelier.mjs",
            "gallery.js",
            "gallery.css",
            "lib/gallery-state.mjs",
        ):
            page.route(
                "**/web/" + file,
                lambda route, *, file=file: route.fulfill(path=root / "web" / file),
            )
        page.goto("http://atelier.test/")
        page.evaluate("async () => {await import('/plugin/web/atelier.js')}")
        for case in ("drawer", "costume", "replace"):
            check_dialog(page, case)
            print(case, "passed")
        page.evaluate("async () => {await import('/plugin/web/gallery.js')}")
        for case in ("mode", "scene", "cancel"):
            check_gallery_text(page, case)
            print("gallery", case, "passed")
        browser.close()
