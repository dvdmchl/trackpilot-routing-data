"""Arranges the addresses of a country without codes of its municipalities, as Overture Maps has them, into the places of a
pack (trackpilot-android #258): a municipality is known by its name, and by its region where the source has one.
"""
import collections
import statistics

from search_pack import Place, importance

# `position` is (lat, lon) in 1e-5 degree. `street` is "" in a village without street names, `number` None for an address
# whose label nobody could type; it still counts for the place it is at.
Address = collections.namedtuple("Address", "part street position number postcode")

# Municipalities of one name in one region are told apart by the empty land between them, in km. In Slovakia the parts of one
# lie at most 5.5 km from the next; of the namesakes only the two Jamník near Liptovský Mikuláš are nearer and stay one.
APART = 8
# A few addresses in the wrong place are no municipality.
FEWEST = 10
# 1/100 000 degree in km, north and east in the middle of Slovakia (2 % less than in Austria), and the side of the squares
# that are compared.
KM_NORTH, KM_EAST = 0.001112, 0.000735
SQUARE = 1_000


class IncompleteSource(ValueError):
    pass


def _middle(addresses):
    """The median: unlike the mean it stays in the village when a single address is on the other side of the country."""
    lats, lons = zip(*(address.position for address in addresses))
    return statistics.median_low(lats), statistics.median_low(lons)


def _split(positions):
    """The number of the settlement of each position, from 0 on, where those of one name lie APART."""
    squares = collections.Counter((lat // SQUARE, lon // SQUARE) for lat, lon in positions)

    def far(a, b):
        return ((a[0] - b[0]) * KM_NORTH * SQUARE) ** 2 + ((a[1] - b[1]) * KM_EAST * SQUARE) ** 2

    groups, left = [], set(squares)
    while left:
        group, todo = [], [min(left)]
        left.remove(todo[0])
        while todo:
            square = todo.pop()
            group.append(square)
            near = [other for other in left if far(square, other) < APART ** 2]
            left.difference_update(near)
            todo += near
        groups.append(group)
    groups.sort(key=lambda group: (-sum(squares[s] for s in group), min(group)))
    towns = [group for group in groups if sum(squares[s] for s in group) >= FEWEST] or groups[:1]
    number = {square: min(range(len(towns)), key=lambda t: min(far(square, other) for other in towns[t])) for square in squares}
    return [number[lat // SQUARE, lon // SQUARE] for lat, lon in positions]


def arrange(towns, expected=None):
    """
    (places in the order of the pack, report) of the towns {(name of the region or "", name of the municipality): addresses}.
    Fails when there is less than `expected`.
    """
    out = []
    report = {"house numbers": 0, "house numbers without a position": 0, "municipalities": 0, "parts": 0, "streets": 0,
              "municipalities told apart": 0}

    def add(kind, name, parent, addresses, own=()):
        """`own` are the addresses directly at the place, of all those in it."""
        postcodes = {address.postcode for address in own}
        numbers = [address.number for address in own if address.number]
        report["house numbers"] += len(numbers)
        out.append(Place(kind, name, parent, _middle(addresses), importance(len(addresses)),
                         postcodes.pop() if len(postcodes) == 1 else None, numbers))
        return len(out) - 1

    regions = collections.defaultdict(list)
    for (region, _), addresses in towns.items():
        regions[region] += addresses
    above = {"": None}
    for region in sorted(regions.keys() - {""}):
        above[region] = add("region", region, None, regions[region])
        out[above[region]].rank = 0
    for (region, name), all_addresses in sorted(towns.items()):
        settlements = collections.defaultdict(list)
        for address, settlement in zip(all_addresses, _split([a.position for a in all_addresses])):
            settlements[settlement].append(address)
        report["municipalities"] += len(settlements)
        report["municipalities told apart"] += len(settlements) if len(settlements) > 1 else 0
        for _, addresses in sorted(settlements.items()):
            town = add("municipality", name, above[region], addresses)
            parts = collections.defaultdict(lambda: collections.defaultdict(list))
            for address in addresses:
                parts[address.part][address.street].append(address)
            for part, streets in sorted(parts.items()):
                inside = [address for group in streets.values() for address in group]
                index = add("part", part, town, inside, streets.pop("", ()))
                report["parts"] += 1
                if part == name:
                    # A town is where its centre is, not in the middle of all its villages.
                    out[town].position = out[index].position
                for street, group in sorted(streets.items()):
                    add("street", street, index, group, group)
                    report["streets"] += 1
    for what, least in (expected or {}).items():
        if report[what] < least:
            raise IncompleteSource(f"Only {report[what]} {what}, at least {least} expected")
    report["places"] = len(out)
    return out, report
