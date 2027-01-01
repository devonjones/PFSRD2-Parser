import copy
import functools
import json
import os
import sys

from bs4 import BeautifulSoup

from pfsrd2.constants import ORC_LICENSE
from pfsrd2.data import get_data
from pfsrd2.sql import get_db_path
from universal.files import char_replace, makedirs
from universal.universal import entity_pass, parse_universal, remove_empty_sections_pass

# TODO markdown the licenses


def parse_license(filename, options):
    basename = os.path.basename(filename)
    if not options.stdout:
        sys.stderr.write(f"{basename}\n")
    details = parse_universal(filename, max_title=4, cssclass="main")
    ogl, sec8 = ogl_pass(details)
    ogl["sections"] = entity_pass(sec8)
    additional_sections_pass(ogl)
    remove_empty_sections_pass(ogl)
    basename.split("_")
    # if not options.skip_schema:
    # validate_against_schema(struct, "trait.schema.json")
    if not options.dryrun:
        output = options.output
        jsondir = makedirs(output, "license")
        write_license(jsondir, ogl)
    elif options.stdout:
        print(json.dumps(ogl, indent=2))


def ogl_pass(details):
    license = details[1]["sections"][0]
    # HTML5 update: Section 8 entries are now parsed as subsections (h3 tags)
    # instead of being in a separate ctl00_RadDrawer1_Content_MainContent_FullSourcesLabel span
    sec8 = license.pop("sections", [])
    bs = BeautifulSoup(license["text"].strip(), "html.parser")
    # Remove old ASP.NET elements if present (pre-HTML5 compatibility)
    span = bs.find(id="ctl00_RadDrawer1_Content_MainContent_FullSourcesLabel")
    if span:
        span.decompose()
    if bs.table:
        bs.table.decompose()
    # Find the last <p> tag (COPYRIGHT NOTICE) to append Masterwork Tools attribution
    last_p = bs.find_all("p")[-1]
    new_b = bs.new_tag("b")
    new_b.string = "Pathfinder Open Reference"
    last_p.append(new_b)
    last_p.append(". © 2023 Masterwork Tools LLC, Authors: Devon Jones, Monica Jones.")
    license["text"] = str(bs).strip()
    return license, sec8


def additional_sections_pass(ogl):
    added_sections = get_data("additional_ogl.json")
    section_names = [s["name"] for s in ogl["sections"]]
    for section in added_sections:
        assert section["name"] not in section_names, "Section 8 conflict: {}".format(
            section["name"]
        )
        # "evidence" stays here: the licence file is published
        ogl["sections"].append({k: section[k] for k in ("name", "type", "text")})


def write_license(jsondir, struct):
    print("{}: {}".format("license", struct["name"]))
    filename = create_license_filename(jsondir, struct)
    fp = open(filename, "w")
    json.dump(struct, fp, indent=2, sort_keys=True)
    fp.close()


def create_license_filename(jsondir, struct):
    title = jsondir + "/" + char_replace(struct["name"]) + ".json"
    return os.path.abspath(title)


def get_license(license, attribution_section, sec_8, sources):
    new_sec_8 = []
    missing_sources = []
    for source in sources:
        found = False
        for sec in sec_8:
            if sec["name"] == source["name"]:
                new_sec_8.append(sec)
                found = True
                break
        if not found:
            missing_sources.append(source["name"])
    if missing_sources:
        for name in missing_sources:
            print(f"Warning: Source not found in license: {name}")
    attribution_section["sections"] = new_sec_8
    return license


SOURCE_LICENSES = os.path.join(os.path.dirname(__file__), "..", "overrides", "source_licenses.json")


def _unique_keys(pairs):
    keys = [k for k, _ in pairs]
    dupes = {k for k in keys if keys.count(k) > 1}
    assert not dupes, f"source_licenses.json repeats {sorted(dupes)}"
    return dict(pairs)


@functools.cache
def source_licenses():
    """overrides/source_licenses.json: each AoN source's license and the
    evidence for it (vzq2). AoN marks pages by rules edition, not license:
    Guns & Gears and Pathfinder #193-#200 pages lack Legacy Content though
    the books print the OGL."""
    with open(SOURCE_LICENSES, encoding="utf-8") as f:
        table = json.load(f, object_pairs_hook=_unique_keys)
    for name, entry in table.items():
        assert entry.get("license") in ("OGL", "ORC") and entry.get(
            "evidence"
        ), f"{name}: source_licenses.json needs license OGL or ORC, and evidence"
        kind = entry["evidence"].get("kind")
        assert kind in ("print", "pdf", "paizo_page", "decision"), (name, kind)
        if kind == "decision":
            assert entry.get("decided_by") and entry.get(
                "date"
            ), f"{name}: a license decision needs decided_by and date"
    return table


def source_is_orc(name):
    """Whether the AoN source `name` is published under the ORC; fails on a
    source the table lacks, as its license is then unknown."""
    entry = source_licenses().get(name)
    assert entry, (
        f"{name!r} is not in overrides/source_licenses.json: add it, with the"
        " evidence its printing gives for its license"
    )
    return entry["license"] == "ORC"


def book_is_orc(sources):
    """Whether the first of `sources` is ORC, by the table; fails if the table
    lacks it, as a later book's license would be a guess."""
    return source_is_orc(sources[0]["name"])


ORC_CREDITS = os.path.join(os.path.dirname(__file__), "..", "overrides", "orc_credits.json")


def load_orc_credits():
    """ORC credits for sources the store lacks, as store-shaped sections."""
    with open(ORC_CREDITS, encoding="utf-8") as f:
        credits = json.load(f)["credits"]
    return [{k: c[k] for k in ("name", "type", "text")} for c in credits]


def get_orc_license(sources):
    def _get_sec_8():
        path = get_db_path("open_game_license_version_10a.json")
        with open(path) as f:
            license_data = json.load(f)
        return license_data["sections"]

    license = copy.deepcopy(ORC_LICENSE)  # later passes write into it
    sec_8 = _get_sec_8()
    # after the store's, so the store wins (get_license takes the first match)
    sec_8 = sec_8 + load_orc_credits()
    result = get_license(license, license["sections"][0], sec_8, sources)
    for source in sources:
        found = any(sec["name"] == source["name"] for sec in sec_8)
        if not found:
            print(f"Could not find source in license: {source['name']}")
    return result


def get_ogl_license(sources, fallback=None):
    """The OGL with each source's section 15 entry from the store. `fallback`
    is a book's own printed entries, used for a source the store lacks: with
    it, a source neither has is an error."""
    path = get_db_path("open_game_license_version_10a.json")
    with open(path) as f:
        license_data = json.load(f)
    license = license_data
    license["subtype"] = "license"
    license["license"] = license["name"]
    sec_8 = license_data["sections"]
    if fallback is not None:
        # after the store's, so the store wins; copied, as later passes write into it
        sec_8 = sec_8 + copy.deepcopy(fallback)
        named = {sec["name"] for sec in sec_8}
        missing = [s["name"] for s in sources if s["name"] not in named]
        assert not missing, f"no section 15 entry for {missing}"
    result = get_license(license, license, sec_8, sources)
    for source in sources:
        found = any(sec["name"] == source["name"] for sec in sec_8)
        if not found:
            print(f"Could not find source in license: {source['name']}")
    return result


POR_SECTION = {
    "name": "Pathfinder Open Reference",
    "type": "section",
    "text": "<b>Pathfinder Open Reference</b> © 2023 Masterwork Tools LLC, Authors: Devon Jones, Monica Jones.",
}


def ogl_source_license(source, fallback=None):
    """An OGL source record's own license: its OGL entry, then ours."""
    license = get_ogl_license([source], fallback)
    license["sections"].append(dict(POR_SECTION))
    return license


def license_pass(struct, sources=None, fallback=None, orc=None):
    """The license for struct's sources, or for the given books when content
    printed in other books (a feat's called actions) shares struct's page.
    `fallback` is get_ogl_license's: a book's printed section 15 entries.
    `orc` overrides the table: a remastered printing that AoN carries as its
    legacy source record (qnmf), or a corpus book not on AoN (always OGL)."""
    if sources is None:
        sources = struct["sources"]
    if orc is None:
        orc = book_is_orc(sources)
    if orc:
        assert fallback is None, "a printed section 15 is OGL only"
        license = get_orc_license(sources)
    else:
        license = get_ogl_license(sources, fallback)
    struct["license"] = license


def licensed_books(sources, extra_sources):
    """The page's books, then any other book some of its content was printed in."""
    books = list(sources)
    for source in extra_sources:
        if source["name"] not in [book["name"] for book in books]:
            books.append(source)
    return books


def license_consolidation_pass(struct):
    def _get_licenses(struct):
        retlist = []
        if "license" in struct:
            retlist.append(struct["license"])
            del struct["license"]
        for _k, v in struct.items():
            if isinstance(v, dict):
                retlist.extend(_get_licenses(v))
            elif isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        retlist.extend(_get_licenses(item))
        return retlist

    licenses = _get_licenses(struct)
    ogl = licenses.pop(0)
    for sl in licenses:
        section_names = [s["name"] for s in ogl["sections"]]
        for section in sl["sections"]:
            if section["name"] not in section_names:
                ogl["sections"].append(section)
    struct["license"] = ogl
