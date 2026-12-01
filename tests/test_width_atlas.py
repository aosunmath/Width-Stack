"""Check that the atlas's exact labels are supported by polygon arithmetic."""
from functools import cache
import json
from math import gcd, isqrt
from pathlib import Path
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "content" / "width-atlas.html"
UNIT = 10**30
TRIANGULAR = {"rhombic", "equilateral"}


def cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def hull(points):
    points = sorted(set(points))

    def chain(ordered):
        result = []
        for point in ordered:
            while len(result) >= 2 and cross(result[-2], result[-1], point) <= 0:
                result.pop()
            result.append(point)
        return result

    if len(points) <= 1:
        return tuple(points)
    return tuple(chain(points)[:-1] + chain(reversed(points))[:-1])


def norm_squared(x, y, shape):
    return x*x + y*y + (x*y if shape in TRIANGULAR else 0)


@cache
def square_free_parts(n):
    for multiplier in range(isqrt(n), 0, -1):
        if n % (multiplier*multiplier) == 0:
            return n // (multiplier*multiplier), multiplier


def edges(poly):
    return zip(poly, poly[1:] + poly[:1])


def perimeter(poly, shape):
    terms = {}
    for a, b in edges(poly):
        radicand, coefficient = square_free_parts(norm_squared(b[0] - a[0], b[1] - a[1], shape))
        terms[radicand] = terms.get(radicand, 0) + coefficient
    return tuple(sorted(terms.items()))


@cache
def root_bounds(radicand):
    scaled = radicand * UNIT**2
    lower = isqrt(scaled)
    return lower, lower + (lower**2 != scaled)


@cache
def bounds(terms):
    return tuple(sum(root_bounds(d)[i] * m for d, m in terms) for i in (0, 1))


def orbit(shape, x, y):
    if shape in {"square", "rhombic"}:
        return tuple(sorted(((x, y), (-x, -y))))
    triangular = shape == "equilateral"
    points = set()
    for _ in range(6 if triangular else 4):
        points.add((x, y))
        points.add((x + y, -y) if triangular else (x, -y))
        x, y = (-y, x + y) if triangular else (-y, x)
    return tuple(sorted(points))


def full_capacity(poly):
    if len(poly) == 2:
        a, b = poly
        return gcd(b[0] - a[0], b[1] - a[1])
    twice_area = abs(sum(a[0]*b[1] - a[1]*b[0] for a, b in edges(poly)))
    boundary = sum(gcd(b[0] - a[0], b[1] - a[1]) for a, b in edges(poly))
    return (twice_area + boundary) // 2


def sector_capacity(poly, shape, total):
    if shape == "equilateral":
        # A 60-degree closed sector counts two boundary rays with direction (1, 0)
        # up to rotation. The shared ray inside the sector is counted once.
        axis = max(2*x + y for x, y in poly) // 2
        return (total + 6*axis) // 6
    if shape == "isosceles":
        # Off the mirrors, an orbit has eight points. On the mirrors it has four.
        axis = max(x for x, _ in poly)
        diagonal = max(x + y for x, y in poly) // 2
        return (total + 4*(axis + diagonal)) // 8
    return total


class WidthAtlasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        html = SOURCE.read_text(encoding="utf-8")
        data = json.loads(html.split("window.WIDTH_DATA=", 1)[1].split(";\n", 1)[0])
        cls.rows = {shape["id"]: shape["rows"] for shape in data["shapes"]}
        cls.polygons = [
            tuple(map(tuple, poly)) for poly in json.loads(
                html.split("const polygons=", 1)[1].split(";for", 1)[0]
            )
        ]
        cls.exact_through = json.loads(html.split("const exactThrough = ", 1)[1].split(";", 1)[0])

    def test_witness_has_capacity_and_matches_stored_torus_radicals(self):
        for shape, rows in self.rows.items():
            for index in {row["vertices"] for row in rows}:
                poly = self.polygons[index]
                start = poly.index(min(poly))
                ordered = poly[start:] + poly[:start]
                with self.subTest(shape=shape, polygon=index):
                    self.assertIn(hull(poly), (ordered, ordered[:1] + ordered[:0:-1]))
                    self.assertEqual(set(poly), {point for x, y in poly for point in orbit(shape, x, y)})
            for row in rows:
                poly = self.polygons[row["vertices"]]
                total = full_capacity(poly)
                capacity = sector_capacity(poly, shape, total)
                with self.subTest(shape=shape, p=row["p"]):
                    self.assertEqual(total + 1, row["pointCount"])
                    self.assertEqual(capacity, row["capacity"])
                    self.assertGreaterEqual(capacity, row["p"])
                    if "terms" in row:
                        self.assertEqual(perimeter(poly, shape), tuple((d, 2*m) for d, m in row["terms"]))

    def test_exact_prefixes_for_rhombic_and_triangles(self):
        for shape in ("rhombic", "equilateral", "isosceles"):
            with self.subTest(shape=shape):
                self.verify_exact_prefix(shape)

    def verify_exact_prefix(self, shape):
        count = self.exact_through[shape]
        rows = self.rows[shape][:count]
        expected = [perimeter(self.polygons[row["vertices"]], shape) for row in rows]
        for a, b in zip(expected, expected[1:]):
            self.assertTrue(a == b or bounds(a)[1] < bounds(b)[0])
        upper = bounds(expected[-1])[1]

        # Any potentially cheaper polygon has Per(P) >= 4|v| for each vertex v,
        # since it contains the segment [-v, v]. Integer coordinates satisfy
        # |x|, |y| <= 2|v| in either basis. Generate complete symmetry orbits.
        limit = upper // (2*UNIT)
        orbits = {
            orbit(shape, x, y)
            for x in range(-limit, limit + 1)
            for y in range(-limit, limit + 1)
            if (x or y) and norm_squared(x, y, shape) * (4*UNIT)**2 <= upper**2
        }
        orbits = sorted(points for points in orbits if bounds(perimeter(hull(points), shape))[0] <= upper)
        found = set()

        def visit(current, start):
            for i in range(start, len(orbits)):
                poly = hull((*current, *orbits[i]))
                if poly == current:
                    continue
                cost = perimeter(poly, shape)
                lower, _ = bounds(cost)
                if lower > upper:
                    continue  # Perimeter is monotone under convex inclusion.
                capacity = sector_capacity(poly, shape, full_capacity(poly))
                if capacity:
                    index = min(count, capacity) - 1
                    if cost == expected[index]:
                        found.add(cost)
                    else:
                        self.assertGreater(lower, bounds(expected[index])[1], (shape, index + 1, poly))
                visit(poly, i + 1)

        visit((), 0)
        self.assertEqual(found, set(expected))
