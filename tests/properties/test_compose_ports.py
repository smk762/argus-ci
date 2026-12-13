"""Properties of suite-rules/compose_ports.py (compose-loopback), with `ipaddress` as the second implementation."""
from __future__ import annotations

import ipaddress
import sys
import unittest
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import load  # noqa: E402

cp = load("suite-rules/compose_ports.py", "compose_ports")

VARS = st.sampled_from(["BIND", "PORT", "_x", "A1"])
# Text made of the pieces interpolation reads, so `${`, `:-` and `}` meet far more often than in random text.
interp_text = st.lists(st.one_of(st.sampled_from(["$", "$$", "${", "}", ":-", "-", ":?", "?", ":+", "+", "{"]),
                                 VARS, st.text(max_size=4)), max_size=30).map("".join)
ports = st.integers(0, 65535).map(str)
port_specs = st.one_of(ports, st.tuples(st.integers(0, 65535), st.integers(0, 65535)).map(
    lambda t: f"{min(t)}-{max(t)}"))
ipv4 = st.ip_addresses(v=4).map(str)
ipv6 = st.ip_addresses(v=6).map(str)


class Interpolate(unittest.TestCase):
    @given(st.one_of(interp_text, st.text()))
    @example("${A:-" * 1000 + "}" * 1000)  # nested past Python's recursion limit: was a RecursionError
    def test_never_raises(self, text: str) -> None:
        got = cp.interpolate(text)
        self.assertTrue(got is None or isinstance(got, str))

    @given(st.text().filter(lambda s: "$" not in s))
    def test_text_without_a_dollar_is_unchanged(self, text: str) -> None:
        self.assertEqual(cp.interpolate(text), text)


class ParseShort(unittest.TestCase):
    @given(ip=st.one_of(st.none(), ipv4, ipv6, st.just("localhost")), host=st.one_of(st.none(), port_specs),
           container=port_specs, proto=st.sampled_from(["", "/tcp", "/udp", "/sctp"]))
    def test_round_trips_a_generated_spec(self, ip: str | None, host: str | None, container: str, proto: str) -> None:
        if ip is None:
            spec = f"{host}:{container}" if host is not None else container
        else:
            shown = f"[{ip}]" if ":" in ip else ip
            spec = f"{shown}:{host or ''}:{container}"
        self.assertEqual(cp.parse_short(spec + proto), (ip, host, container), spec + proto)


IP_LIKE = st.one_of(
    st.text(max_size=20), ipv4, ipv6, st.sampled_from(["localhost", "LOCALHOST", "[::1]", "::1", "127.1"]),
    st.lists(st.one_of(st.integers(-1, 300).map(str), st.sampled_from(["01", "+1", " 1", "1 ", "1_0", "٣", ""])),
             min_size=4, max_size=4).map(lambda p: "127." + ".".join(p[1:])))


def _oracle_loopback(ip: str) -> bool:
    ip = ip.strip()
    if ip.startswith("[") and ip.endswith("]") and len(ip) > 2:
        ip = ip[1:-1]
    if ip.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return False


class Loopback(unittest.TestCase):
    @given(IP_LIKE)
    @example("127.0.0.01")  # these parsed as int() parts: Docker reads none of them as 127.0.0.0/8
    @example("127.+1.0.0")
    @example("127.0 .0.1")
    @example("127.1_0.0.1")
    @example("127.٣.0.0")
    def test_loopback_implies_ipaddress_says_loopback(self, ip: str) -> None:
        if cp._loopback(ip):
            self.assertTrue(_oracle_loopback(ip), ip)

    @given(st.one_of(st.ip_addresses(v=4, network="127.0.0.0/8").map(str), st.just("::1"), st.just("[::1]")))
    def test_every_loopback_address_passes(self, ip: str) -> None:
        self.assertTrue(cp._loopback(ip))


off_loopback = st.one_of(ipv4, ipv6).filter(lambda ip: not ipaddress.ip_address(ip).is_loopback)


class PortProblem(unittest.TestCase):
    @given(ip=st.one_of(st.none(), off_loopback), host=st.one_of(st.none(), port_specs), container=port_specs,
           proto=st.sampled_from(["", "/tcp", "/udp"]), wrap=st.sampled_from(["{}", "${{BIND:-{}}}", "${{BIND-{}}}"]))
    def test_no_spec_without_a_loopback_ip_passes(self, ip: str | None, host: str | None, container: str,
                                                  proto: str, wrap: str) -> None:
        if ip is None:
            spec = f"{host}:{container}" if host is not None else container
        else:
            shown = f"[{ip}]" if ":" in ip else ip
            spec = f"{wrap.format(shown)}:{host or ''}:{container}"
        self.assertIsNotNone(cp._port_problem(spec + proto), spec + proto)
        self.assertIsNotNone(cp._port_problem({"target": int(container.split("-")[0]), "host_ip": ip}))

    @given(st.one_of(st.text(), st.integers(), st.none(), st.booleans(),
                     st.dictionaries(st.sampled_from(sorted(cp._LONG)), st.one_of(st.text(), st.integers()))))
    def test_never_raises(self, item: object) -> None:
        got = cp._port_problem(item)
        self.assertTrue(got is None or isinstance(got, str))


if __name__ == "__main__":
    unittest.main()
