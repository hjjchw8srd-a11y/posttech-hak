import argparse
import json
from hashlib import sha256
from pathlib import Path


def distance_squared(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    ratio = (
        max(
            0,
            min(
                1,
                ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy)
                / (dx * dx + dy * dy),
            ),
        )
        if dx or dy
        else 0
    )
    return (point[0] - start[0] - ratio * dx) ** 2 + (
        point[1] - start[1] - ratio * dy
    ) ** 2


def ring(points, tolerance):
    keep = {0, len(points) - 1}
    pending = [(0, len(points) - 1)]
    while pending:
        first, last = pending.pop()
        if last - first < 2:
            continue
        index = max(
            range(first + 1, last),
            key=lambda i: distance_squared(points[i], points[first], points[last]),
        )
        if (
            distance_squared(points[index], points[first], points[last])
            > tolerance * tolerance
        ):
            keep.add(index)
            pending.extend(((first, index), (index, last)))
    simplified = [points[i] for i in sorted(keep)]
    return simplified if len(simplified) >= 4 else points


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tolerance", type=float, default=0.015)
    args = parser.parse_args()
    original = args.input.read_bytes()
    data = json.loads(original)
    for feature in data["features"]:
        geometry = feature["geometry"]
        if geometry["type"] == "Polygon":
            geometry["coordinates"] = [
                ring(points, args.tolerance) for points in geometry["coordinates"]
            ]
        elif geometry["type"] == "MultiPolygon":
            geometry["coordinates"] = [
                [ring(points, args.tolerance) for points in polygon]
                for polygon in geometry["coordinates"]
            ]
    result = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    args.output.write_bytes(result)
    print(
        json.dumps(
            {
                "source_sha256": sha256(original).hexdigest(),
                "output_sha256": sha256(result).hexdigest(),
                "source_bytes": len(original),
                "output_bytes": len(result),
                "features": len(data["features"]),
                "tolerance_degrees": args.tolerance,
            }
        )
    )


if __name__ == "__main__":
    main()
