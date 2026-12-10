from pathlib import Path

import pytest

from eager.script import (
    IncludeError,
    ParsedDialogue,
    ParsedLabel,
    parse_file,
    to_graph,
    validate,
)


def test_resolve_includes_inlines_scenes(tmp_path: Path):
    sub_file = tmp_path / "sub.es"
    sub_file.write_text(
        """## Sub Scene --- sub_scene
hoshiko: "Hello from included scene!"
<<
""",
        encoding="utf-8",
    )

    main_file = tmp_path / "main.es"
    main_file.write_text(
        f"""@include "{sub_file.name}"
## Start --- start
> sub_scene
""",
        encoding="utf-8",
    )

    items = parse_file(main_file)
    assert any(isinstance(it, ParsedLabel) and it.name == "sub_scene" for it in items)
    assert any(isinstance(it, ParsedDialogue) and it.speaker == "hoshiko" for it in items)

    graph = to_graph(items)
    assert "start" in graph.nodes
    assert "sub_scene" in graph.nodes
    val = validate(items)
    assert val.is_valid


def test_resolve_includes_circular_error(tmp_path: Path):
    file_a = tmp_path / "a.es"
    file_b = tmp_path / "b.es"
    file_a.write_text(f'@include "{file_b.name}"\n## A --- a\n<<\n', encoding="utf-8")
    file_b.write_text(f'@include "{file_a.name}"\n## B --- b\n<<\n', encoding="utf-8")

    with pytest.raises(IncludeError, match="Circular include"):
        parse_file(file_a)


def test_resolve_includes_missing_file_error(tmp_path: Path):
    main_file = tmp_path / "main.es"
    main_file.write_text('@include "nonexistent.es"\n## Start --- start\n<<\n', encoding="utf-8")

    with pytest.raises(IncludeError, match="Included file not found"):
        parse_file(main_file)


def test_resolve_includes_path_traversal_error(tmp_path: Path):
    sub_dir = tmp_path / "project"
    sub_dir.mkdir()
    outside = tmp_path / "secret.es"
    outside.write_text("## Secret --- secret\n<<\n", encoding="utf-8")
    main_file = sub_dir / "main.es"
    main_file.write_text('@include "../secret.es"\n## Start --- start\n<<\n', encoding="utf-8")

    with pytest.raises(IncludeError, match="Path traversal detected"):
        parse_file(main_file)


def test_to_graph_ignores_parsed_include():
    from eager.script import ParsedInclude, parse_graph

    graph = parse_graph('@include "other.es"\n## Start --- start\nHello\n<<\n')
    assert not any(isinstance(item, ParsedInclude) for item in graph.preamble)
    assert not any(isinstance(item, ParsedInclude) for item in graph.nodes["start"].body)


def test_resolve_includes_uses_get_ast_callback(tmp_path: Path):
    from eager.script import parse, resolve_includes

    sub_file = tmp_path / "sub.es"
    sub_file.write_text("## Sub --- sub\nNarrator: From disk\n", encoding="utf-8")
    main_items = parse('@include "sub.es"\n## Main --- main\n> sub\n')

    calls: list[Path] = []
    cached_sub = parse("## Sub --- sub\nNarrator: From cache\n")

    def get_ast(p: Path):
        calls.append(p)
        return cached_sub

    resolved = resolve_includes(main_items, tmp_path, get_ast=get_ast)
    assert calls == [sub_file.resolve()]
    assert any(isinstance(it, ParsedDialogue) and it.text == "From cache" for it in resolved)


def test_include_inside_if_block_is_resolved(tmp_path: Path):
    # Regression: @include inside @if/@else was silently dropped.
    sub_file = tmp_path / "sub.es"
    sub_file.write_text("Narrator: From included fragment.\n", encoding="utf-8")
    main_file = tmp_path / "main.es"
    main_file.write_text(
        f"""## Start --- start
@if true
@include "{sub_file.name}"
@end
""",
        encoding="utf-8",
    )
    items = parse_file(main_file)
    graph = to_graph(items)
    texts = [
        getattr(ins, "text", None) for ins in graph.nodes["start"].instructions
    ]
    assert "From included fragment." in texts
    # discover_includes must also see through the @if block.
    from eager.script.includes import discover_includes

    discovered = {p.name for p in discover_includes(main_file)}
    assert discovered == {"main.es", "sub.es"}
