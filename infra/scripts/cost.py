"""What an environment costs a month, from Azure's public price list (no account needed).

    python infra/scripts/cost.py             the three sizes of docs/runbooks/cloud-deployment.md
    python infra/scripts/cost.py --json      the prices it used

It asks https://prices.azure.com for today's pay-as-you-go prices in Central India, in dollars and
without tax, and multiplies. The amounts below are assumptions; change them to yours. Not in it: the
AI, speech and email vendors, support plans, and discounts for a promise of one or three years.
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date

API = "https://prices.azure.com/api/retail/prices"
HOURS = 730


@dataclass(frozen=True)
class Meter:
    """One line of the price list; the first of its steps that isn't free."""

    query: str
    product: str
    meter: str
    sku: str = ""


HERE = "armRegionName eq 'centralindia' and priceType eq 'Consumption' and serviceName eq "
WORLD = "priceType eq 'Consumption' and serviceName eq "


def machine(size: str) -> Meter:
    return Meter(
        f"{HERE}'Virtual Machines' and armSkuName eq 'Standard_{size}'",
        "Virtual Machines Dasv5 Series",
        size[:-3] + " v5",
        f"Standard_{size}",
    )


METERS = {
    "D2as_v5": machine("D2as_v5"),
    "D4as_v5": machine("D4as_v5"),
    "D8as_v5": machine("D8as_v5"),
    "postgres core": Meter(
        f"{HERE}'Azure Database for PostgreSQL' and skuName eq '1 vCore'",
        "Azure Database for PostgreSQL Flexible Server General Purpose Ddsv5 Series Compute",
        "vCore",
    ),
    "postgres disk": Meter(
        f"{HERE}'Azure Database for PostgreSQL'",
        "Azure Database for PostgreSQL Flex Server Storage",
        "Storage Data Stored",
    ),
    "redis B3": Meter(
        f"{HERE}'Redis Cache'", "Azure Managed Redis - Balanced", "B3 Cache Instance"
    ),
    "redis B5": Meter(
        f"{HERE}'Redis Cache'", "Azure Managed Redis - Balanced", "B5 Cache Instance"
    ),
    "redis B10": Meter(
        f"{HERE}'Redis Cache'", "Azure Managed Redis - Balanced", "B10 Cache Instance"
    ),
    "front door": Meter(
        f"{WORLD}'Azure Front Door Service' and armRegionName eq 'Zone 5'",
        "Azure Front Door",
        "Premium Base Fees",
    ),
    "front door in": Meter(
        f"{WORLD}'Azure Front Door Service' and armRegionName eq 'Zone 5'",
        "Azure Front Door",
        "Premium Data Transfer In",
    ),
    "front door out": Meter(
        f"{WORLD}'Azure Front Door Service' and armRegionName eq 'Zone 5'",
        "Azure Front Door",
        "Premium Data Transfer Out",
    ),
    "cluster": Meter(
        f"{HERE}'Azure Kubernetes Service'", "Azure Kubernetes Service", "Standard Uptime SLA"
    ),
    "registry": Meter(f"{HERE}'Container Registry'", "Container Registry", "Premium Registry Unit"),
    "nat": Meter(f"{WORLD}'NAT Gateway'", "NAT Gateway", "Standard Gateway"),
    "balancer": Meter(
        f"{WORLD}'Load Balancer'",
        "Load Balancer",
        "Standard Included LB Rules and Outbound Rules",
    ),
    "private endpoint": Meter(
        f"{WORLD}'Virtual Network'", "Virtual Network Private Link", "Standard Private Endpoint"
    ),
    "address": Meter(f"{HERE}'Virtual Network'", "IP Addresses", "Standard IPv4 Static Public IP"),
    "logs": Meter(f"{HERE}'Log Analytics'", "Log Analytics", "Analytics Logs Data Ingestion"),
    "files": Meter(
        f"{HERE}'Storage' and productName eq 'General Block Blob v2'",
        "General Block Blob v2",
        "Hot ZRS Data Stored",
    ),
    "recorder's folder": Meter(
        f"{HERE}'Storage' and productName eq 'Premium Files'",
        "Premium Files",
        "Premium LRS Provisioned",
    ),
    "traffic out": Meter(f"{HERE}'Bandwidth'", "Rtn Preference: MGN", "Standard Data Transfer Out"),
}


@dataclass(frozen=True)
class Size:
    """The machines that run all the time (the least of environments/production.tfvars, or the
    average of a busy day), and what people do with them in a month."""

    at_once: int
    interviews: int
    d2: int
    d4: int
    d8: int
    postgres_cores: int
    postgres_gb: int
    redis: str
    logs_gb_a_day: float


# d2: Kubernetes' own machines. d4: general, media and code-runner machines. d8: agents.
SIZES = {
    "small": Size(20, 500, 2, 2 + 2 + 2, 2, 4, 128, "redis B3", 3),
    "medium": Size(60, 3_000, 3, 4 + 3 + 2, 6, 8, 512, "redis B5", 10),
    "large": Size(200, 12_000, 3, 10 + 8 + 4, 20, 16, 1024, "redis B10", 25),
}
# What one interview of 45 minutes leaves behind: screen, camera, sound and the third eye.
GB_RECORDED = 0.8
# Watched again by the hiring team, and sent to the candidate while talking.
GB_WATCHED, GB_LIVE = 0.4, 0.1
MONTHS_KEPT = 3


def lines(size: Size) -> dict[str, dict[str, float]]:
    """group -> meter -> how many of it in a month."""
    return {
        "Machines": {
            "D2as_v5": size.d2 * HOURS,
            "D4as_v5": size.d4 * HOURS,
            "D8as_v5": size.d8 * HOURS,
            "cluster": HOURS,
        },
        # Twice: the standby costs what the first costs.
        "Database": {
            "postgres core": 2 * size.postgres_cores * HOURS,
            "postgres disk": 2 * size.postgres_gb,
        },
        "Redis": {size.redis: 2 * HOURS},
        "Way in and firewall": {
            "front door": 1,
            "front door in": size.interviews * GB_RECORDED,
            "front door out": size.interviews * GB_WATCHED,
        },
        "Files": {
            "files": size.interviews * GB_RECORDED * MONTHS_KEPT,
            "recorder's folder": 100,
        },
        "Network and registry": {
            "nat": HOURS,
            "balancer": 2 * HOURS,
            "private endpoint": 6 * HOURS,
            "address": 4 * HOURS,
            "registry": 30,
            "traffic out": size.interviews * GB_LIVE,
        },
        "Logs": {"logs": size.logs_gb_a_day * 30},
    }


def price(meter: Meter, cache: dict[str, list[dict[str, object]]]) -> float:
    if meter.query not in cache:
        found: list[dict[str, object]] = []
        asked = urllib.parse.urlencode({"$filter": meter.query}, quote_via=urllib.parse.quote)
        url: str | None = f"{API}?{asked}"
        while url:
            with urllib.request.urlopen(url, timeout=60) as answer:  # noqa: S310 (https, above)
                page = json.load(answer)
            found += page["Items"]
            url = page.get("NextPageLink")
        cache[meter.query] = found
    steps = [
        item
        for item in cache[meter.query]
        if item["productName"] == meter.product
        and item["meterName"] == meter.meter
        and (not meter.sku or item["skuName"] == meter.sku)
        and float(str(item["retailPrice"])) > 0
    ]
    if not steps:
        raise SystemExit(f"not on the price list any more: {meter.product}, {meter.meter}")
    first = min(steps, key=lambda item: float(str(item["tierMinimumUnits"])))
    return float(str(first["retailPrice"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print the prices, not the sums")
    args = parser.parse_args()
    cache: dict[str, list[dict[str, object]]] = {}
    prices = {name: price(meter, cache) for name, meter in METERS.items()}
    if args.json:
        print(json.dumps({"date": date.today().isoformat(), "usd": prices}, indent=2))
        return
    print(f"US dollars a month, Central India, list prices of {date.today().isoformat()}\n")
    sums = {name: lines(size) for name, size in SIZES.items()}
    print(f"| {'':<22} |" + "".join(f" {name:>8} |" for name in SIZES))
    print(f"|{'-' * 24}|" + "".join(f"{'-' * 9}:|" for _ in SIZES))
    totals = dict.fromkeys(SIZES, 0.0)
    for group in sums["small"]:
        row = {}
        for name in SIZES:
            row[name] = sum(count * prices[meter] for meter, count in sums[name][group].items())
            totals[name] += row[name]
        print(f"| {group:<22} |" + "".join(f" {row[name]:>8,.0f} |" for name in SIZES))
    print(f"| {'Together':<22} |" + "".join(f" {totals[name]:>8,.0f} |" for name in SIZES))
    print(
        f"| {'For each interview':<22} |"
        + "".join(f" {totals[name] / SIZES[name].interviews:>8,.2f} |" for name in SIZES)
    )


if __name__ == "__main__":
    main()
