"""Allocate overlong single-character codes to free slots in sbf.dict.yaml.
分配 sbft 中超过指定长度 4 的单字编码到 sbf 的纯字母空位
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SBFT_PATH = PROJECT_DIR / "sbft.dict.yaml"
DEFAULT_BIHUA_PATH = PROJECT_DIR / "bihua.dict.yaml"
DEFAULT_SBF_PATH = PROJECT_DIR / "sbf.dict.yaml"
DEFAULT_OUTPUT_PATH = PROJECT_DIR / "build" / "sbf.dict.yaml"
DEFAULT_REPORT_PATH = PROJECT_DIR / "build" / "sbf_long_code_allocations.tsv"


@dataclass(frozen=True)
class Target:
    text: str
    source_code: str
    weight: int
    stroke_code: str
    source_line: int


@dataclass(frozen=True)
class Slot:
    line_index: int
    line_number: int
    code: str


@dataclass(frozen=True)
class Allocation:
    target: Target
    slot: Slot
    match_reason: str


def data_rows(path: Path):
    """Yield (line number, columns) for rows after the Rime YAML header."""
    data_started = False
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        for line_number, raw_line in enumerate(source, start=1):
            stripped = raw_line.strip()
            if stripped == "...":
                data_started = True
                continue
            if not data_started or not stripped or stripped.startswith("#"):
                continue
            yield line_number, raw_line.rstrip("\r\n").split("\t")


def load_strokes(path: Path) -> dict[str, str]:
    strokes: dict[str, str] = {}
    for _, columns in data_rows(path):
        if len(columns) >= 2 and len(columns[0]) == 1:
            strokes.setdefault(columns[0], columns[1].strip())
    return strokes


def parse_weight(columns: list[str]) -> int:
    if len(columns) < 3:
        return 0
    value = columns[2].strip().split(maxsplit=1)[0]
    try:
        return int(value)
    except ValueError:
        return 0


def load_targets(
    sbft_path: Path,
    strokes: dict[str, str],
    existing_characters: set[str],
    max_length: int,
) -> tuple[list[Target], int, int]:
    """Return one highest-frequency target per character."""
    selected: dict[str, Target] = {}
    overlong_records = 0
    skipped_existing: set[str] = set()

    for line_number, columns in data_rows(sbft_path):
        if len(columns) < 2:
            continue
        text, code = columns[0], columns[1].strip()
        if len(text) != 1 or len(code) <= max_length:
            continue

        overlong_records += 1
        if text in existing_characters:
            skipped_existing.add(text)
            continue
        if text not in strokes:
            raise ValueError(f"{text} 在笔画词典中没有记录（sbft 第 {line_number} 行）")

        target = Target(text, code, parse_weight(columns), strokes[text], line_number)
        previous = selected.get(text)
        if previous is None or (target.weight, -target.source_line) > (
            previous.weight,
            -previous.source_line,
        ):
            selected[text] = target

    targets = sorted(selected.values(), key=lambda item: (-item.weight, item.source_line))
    return targets, overlong_records, len(skipped_existing)


def parse_sbf(path: Path) -> tuple[list[str], set[str], list[Slot]]:
    """Read sbf without normalizing existing lines or line endings."""
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        lines = source.readlines()

    existing_characters: set[str] = set()
    slots: list[Slot] = []
    data_started = False

    for line_index, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if stripped == "...":
            data_started = True
            continue
        if not data_started or not stripped:
            continue

        columns = raw_line.rstrip("\r\n").split("\t")
        if len(columns) >= 2 and len(columns[0]) == 1 and columns[0] != "#":
            existing_characters.add(columns[0])

        # Only this exact placeholder structure may be changed.
        if (
            len(columns) == 4
            and columns[0] == "#"
            and columns[2] == "0"
            and columns[3].strip() == "##"
            and columns[1].isascii()
            and columns[1].isalpha()
        ):
            slots.append(Slot(line_index, line_index + 1, columns[1]))

    return lines, existing_characters, slots


def ordered_pair_position(pair: str, strokes: str) -> tuple[int, int] | None:
    for left in range(len(strokes)):
        if strokes[left] != pair[0]:
            continue
        for right in range(left + 1, len(strokes)):
            if strokes[right] == pair[1]:
                return left, right
    return None


def stroke_match(code: str, target: Target) -> tuple[tuple[int, ...], str]:
    """Rank a slot by how well its shape suffix represents the strokes."""
    strokes = target.stroke_code
    suffix = code[-2:] if len(code) >= 4 else code[-1:]

    if len(suffix) == 2:
        if suffix == strokes[0] + strokes[-1]:
            return (0,), "首笔+末笔"
        if len(strokes) >= 2 and suffix == strokes[:2]:
            return (1,), "首两笔"
        if len(strokes) >= 2 and suffix == strokes[-2:]:
            return (2,), "末两笔"
        contiguous_at = strokes.find(suffix)
        if contiguous_at >= 0:
            return (3, contiguous_at), "连续笔画"
        ordered_at = ordered_pair_position(suffix, strokes)
        if ordered_at is not None:
            return (4, *ordered_at), "顺序笔画"
        present = int(suffix[0] in strokes) + int(suffix[1] in strokes)
        if present == 2:
            return (5,), "双笔匹配"
        if present == 1:
            return (7,), "单笔匹配"
        return (9,), "笔画回退"

    position = strokes.find(suffix)
    if position == 0:
        return (6, 0), "首笔"
    if position == len(strokes) - 1:
        return (6, 1), "末笔"
    if position >= 0:
        return (6, 2, position), "单笔"
    return (9,), "笔画回退"


def slot_rank(slot: Slot, target: Target) -> tuple[int, tuple[int, ...], int, str]:
    stroke_rank, _ = stroke_match(slot.code, target)
    same_second_key = int(slot.code[1] != target.source_code[1])
    # Keep the existing sound-code prefix whenever that prefix still has a slot.
    return same_second_key, stroke_rank, slot.line_number, slot.code


def allocate(targets: list[Target], slots: list[Slot]) -> tuple[list[Allocation], list[Target]]:
    slots_by_initial: dict[str, list[Slot]] = defaultdict(list)
    for slot in slots:
        slots_by_initial[slot.code[0]].append(slot)

    allocations: list[Allocation] = []
    unallocated: list[Target] = []
    for target in targets:
        candidates = slots_by_initial.get(target.source_code[0], [])
        if not candidates:
            unallocated.append(target)
            continue

        slot = min(candidates, key=lambda item: slot_rank(item, target))
        candidates.remove(slot)
        _, stroke_reason = stroke_match(slot.code, target)
        prefix_reason = (
            "同声码前缀"
            if slot.code[:2] == target.source_code[:2]
            else "同首键回退"
        )
        allocations.append(
            Allocation(target, slot, f"{prefix_reason}；{stroke_reason}")
        )

    return allocations, unallocated


def write_dictionary(lines: list[str], allocations: list[Allocation], output_path: Path) -> None:
    output_lines = lines.copy()
    for allocation in allocations:
        line_index = allocation.slot.line_index
        placeholder = output_lines[line_index]
        if not placeholder.startswith("#\t"):
            raise RuntimeError(f"第 {line_index + 1} 行已不是空位，停止写入")
        output_lines[line_index] = allocation.target.text + placeholder[1:]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as output:
        output.writelines(output_lines)


def write_report(
    allocations: list[Allocation], unallocated: list[Target], report_path: Path
) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", encoding="utf-8", newline="") as report:
        report.write("状态\t字\t原编码\t词频\t笔画\t分配编码\tsbf行号\t匹配方式\n")
        for item in allocations:
            report.write(
                f"已分配\t{item.target.text}\t{item.target.source_code}\t"
                f"{item.target.weight}\t{item.target.stroke_code}\t{item.slot.code}\t"
                f"{item.slot.line_number}\t{item.match_reason}\n"
            )
        for target in unallocated:
            report.write(
                f"未分配\t{target.text}\t{target.source_code}\t{target.weight}\t"
                f"{target.stroke_code}\t\t\t同声码首字母空位不足\n"
            )


def validate_output(
    source_lines: list[str], output_path: Path, allocations: list[Allocation]
) -> None:
    with output_path.open("r", encoding="utf-8", newline="") as output:
        output_lines = output.readlines()
    if len(source_lines) != len(output_lines):
        raise RuntimeError("生成文件的行数发生变化")

    changed_lines = {item.slot.line_index: item for item in allocations}
    for line_index, (before, after) in enumerate(zip(source_lines, output_lines)):
        allocation = changed_lines.get(line_index)
        if allocation is None:
            if before != after:
                raise RuntimeError(f"未分配的第 {line_index + 1} 行发生变化")
        elif after != allocation.target.text + before[1:]:
            raise RuntimeError(f"第 {line_index + 1} 行没有按预期替换空位")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="按词频和笔画把 sbft 的超长编码单字分配到 sbf 的纯字母空位。"
    )
    parser.add_argument("--sbft", type=Path, default=DEFAULT_SBFT_PATH)
    parser.add_argument("--bihua", type=Path, default=DEFAULT_BIHUA_PATH)
    parser.add_argument("--sbf", type=Path, default=DEFAULT_SBF_PATH)
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    parser.add_argument("-m", "--max-length", type=int, default=4)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.max_length < 0:
        print("错误：最大编码长度不能小于 0。", file=sys.stderr)
        return 2

    missing = [str(path) for path in (args.sbft, args.bihua, args.sbf) if not path.is_file()]
    if missing:
        print(f"错误：找不到文件：{', '.join(missing)}", file=sys.stderr)
        return 2
    if args.output.resolve() == args.sbf.resolve():
        print("错误：输出文件不能覆盖原 sbf；请指定一个新文件。", file=sys.stderr)
        return 2

    lines, existing_characters, slots = parse_sbf(args.sbf)
    strokes = load_strokes(args.bihua)
    targets, overlong_records, skipped_existing = load_targets(
        args.sbft, strokes, existing_characters, args.max_length
    )
    allocations, unallocated = allocate(targets, slots)

    write_dictionary(lines, allocations, args.output)
    validate_output(lines, args.output, allocations)
    write_report(allocations, unallocated, args.report)

    print(f"超过 {args.max_length} 码的原始记录：{overlong_records}")
    print(f"因已存在于 sbf 而跳过的字：{skipped_existing}")
    print(f"可分配的不同字：{len(targets)}")
    print(f"成功分配：{len(allocations)}；未分配：{len(unallocated)}")
    print(f"新词典：{args.output.resolve()}")
    print(f"分配报告：{args.report.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
