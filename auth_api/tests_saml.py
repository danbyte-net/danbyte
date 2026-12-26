"""SAML SP - sign→verify roundtrip + provisioning, with no live IdP.

We mint a throwaway self-signed cert, build a SAML Response + Assertion, sign it
with signxml (as an IdP would), then run it through the SP's
``parse_and_validate`` - proving signature verification, the condition/subject
checks, claim extraction, and (via resolve_user) JIT provisioning all hold. A
tampered assertion must be rejected.
"""
from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta, timezone
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from django.contrib.auth.models import Group, User
from django.test import Client, TestCase
from lxml import etree

from core.models import Organization, Tenant

from .models import IdentityProvider, SamlLoginState, SsoGroupMapping
from .saml import NS, SamlError, parse_and_validate
from .sso import resolve_user

BASE = "https://danbyte.example"
SLUG = "adfs"
ACS = f"{BASE}/api/auth/sso/{SLUG}/acs/"
SP_ENTITY = f"{BASE}/api/auth/sso/{SLUG}/metadata/"
IDP_ENTITY = "https://idp.example/entity"


def _expect(rid):
    """A ``consume_request_id`` stub that accepts exactly one InResponseTo - the
    unit-test stand-in for the DB-backed single-use check in the ACS view."""
    def _consume(in_response_to):
        if in_response_to != rid:
            raise SamlError("Unknown or replayed InResponseTo.")
    return _consume


def _self_signed():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-idp")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(UTC) - timedelta(days=1))
        .not_valid_after(datetime.now(UTC) + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    return key_pem, cert_pem


def _signed_response(key_pem, cert_pem, *, email="alice@example.com",
                     groups=("NetAdmins",), request_id="_req123"):
    from signxml import XMLSigner

    now = datetime.now(UTC)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    later = (now + timedelta(minutes=5)).strftime(fmt)
    now_s = now.strftime(fmt)
    resp = etree.Element(f"{{{NS['samlp']}}}Response", nsmap=NS, ID="_resp1", Version="2.0", IssueInstant=now_s)
    status = etree.SubElement(resp, f"{{{NS['samlp']}}}Status")
    etree.SubElement(status, f"{{{NS['samlp']}}}StatusCode",
                     Value="urn:oasis:names:tc:SAML:2.0:status:Success")
    a = etree.SubElement(resp, f"{{{NS['saml']}}}Assertion", ID="_assert1", Version="2.0", IssueInstant=now_s)
    issuer = etree.SubElement(a, f"{{{NS['saml']}}}Issuer")
    issuer.text = IDP_ENTITY
    subj = etree.SubElement(a, f"{{{NS['saml']}}}Subject")
    nameid = etree.SubElement(subj, f"{{{NS['saml']}}}NameID")
    nameid.text = email
    sc = etree.SubElement(subj, f"{{{NS['saml']}}}SubjectConfirmation",
                          Method="urn:oasis:names:tc:SAML:2.0:cm:bearer")
    etree.SubElement(sc, f"{{{NS['saml']}}}SubjectConfirmationData",
                     Recipient=ACS, NotOnOrAfter=later, InResponseTo=request_id)
    cond = etree.SubElement(a, f"{{{NS['saml']}}}Conditions", NotBefore=now_s, NotOnOrAfter=later)
    ar = etree.SubElement(cond, f"{{{NS['saml']}}}AudienceRestriction")
    aud = etree.SubElement(ar, f"{{{NS['saml']}}}Audience")
    aud.text = SP_ENTITY
    stmt = etree.SubElement(a, f"{{{NS['saml']}}}AttributeStatement")
    ea = etree.SubElement(stmt, f"{{{NS['saml']}}}Attribute", Name="email")
    ev = etree.SubElement(ea, f"{{{NS['saml']}}}AttributeValue")
    ev.text = email
    ga = etree.SubElement(stmt, f"{{{NS['saml']}}}Attribute", Name="groups")
    for g in groups:
        gv = etree.SubElement(ga, f"{{{NS['saml']}}}AttributeValue")
        gv.text = g
    # Sign the Assertion (enveloped), as IdPs commonly do.
    signed = XMLSigner().sign(a, key=key_pem, cert=cert_pem)
    resp.replace(a, signed)
    return base64.b64encode(etree.tostring(resp)).decode()


class SamlRoundtripTests(TestCase):
    def setUp(self):
        self.key_pem, self.cert_pem = _self_signed()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="One", slug="one")
        self.provider = IdentityProvider.objects.create(
            name="ADFS", slug=SLUG, protocol="saml", enabled=True,
            saml_idp_entity_id=IDP_ENTITY,
            saml_idp_sso_url="https://idp.example/sso",
            saml_idp_x509=self.cert_pem.decode(),
            claim_email="email", claim_username="email", claim_groups="groups",
            jit_provisioning=True, default_tenant=self.tenant,
        )
        self.group = Group.objects.create(name="Net Admins")
        SsoGroupMapping.objects.create(
            provider=self.provider, idp_group="NetAdmins", group=self.group
        )

    def test_valid_signed_response_yields_claims_and_provisions(self):
        resp = _signed_response(self.key_pem, self.cert_pem)
        claims = parse_and_validate(
            self.provider, resp, ACS, BASE, consume_request_id=_expect("_req123")
        )
        self.assertEqual(claims["email"], "alice@example.com")
        self.assertEqual(claims["groups"], "NetAdmins")
        user = resolve_user(self.provider, claims)
        self.assertEqual(user.email, "alice@example.com")
        self.assertIn(self.group, user.groups.all())

    def test_wrong_cert_is_rejected(self):
        other_key, other_cert = _self_signed()
        resp = _signed_response(other_key, other_cert)
        with self.assertRaises(SamlError):
            parse_and_validate(
                self.provider, resp, ACS, BASE, consume_request_id=_expect("_req123")
            )

    def test_audience_mismatch_is_rejected(self):
        resp = _signed_response(self.key_pem, self.cert_pem)
        with self.assertRaises(SamlError):
            parse_and_validate(
                self.provider, resp, ACS, "https://evil.example",
                consume_request_id=_expect("_req123"),
            )

    def test_inresponseto_mismatch_is_rejected(self):
        resp = _signed_response(self.key_pem, self.cert_pem, request_id="_other")
        with self.assertRaises(SamlError):
            parse_and_validate(
                self.provider, resp, ACS, BASE, consume_request_id=_expect("_req123")
            )

    def test_unsolicited_response_without_inresponseto_is_rejected(self):
        # No InResponseTo → IdP-initiated / unsolicited → refused (replay-safety).
        resp = _signed_response(self.key_pem, self.cert_pem, request_id="")
        with self.assertRaises(SamlError):
            parse_and_validate(
                self.provider, resp, ACS, BASE,
                consume_request_id=lambda _rid: None,
            )

    def test_replayed_request_id_is_rejected_by_consumer(self):
        # The consumer (DB single-use check) refusing → whole login fails.
        resp = _signed_response(self.key_pem, self.cert_pem)

        def _already_used(_rid):
            raise SamlError("already used")

        with self.assertRaises(SamlError):
            parse_and_validate(
                self.provider, resp, ACS, BASE, consume_request_id=_already_used
            )

    def test_verifies_against_one_of_several_configured_certs(self):
        # IdP rotation / multiple signing certs: the x509 field may hold several
        # concatenated PEMs. A response signed by *any* of them must verify.
        _, wrong_cert = _self_signed()
        self.provider.saml_idp_x509 = (
            wrong_cert.decode() + "\n" + self.cert_pem.decode()
        )
        self.provider.save(update_fields=["saml_idp_x509"])
        resp = _signed_response(self.key_pem, self.cert_pem)
        claims = parse_and_validate(
            self.provider, resp, ACS, BASE, consume_request_id=_expect("_req123")
        )
        self.assertEqual(claims["email"], "alice@example.com")


class SamlBrowserTests(TestCase):
    """An answer signs in the browser that asked, over http and https."""

    def setUp(self):
        key, cert = _self_signed()
        self.key, self.cert = key, cert
        org = Organization.objects.create(name="O", slug="o")
        tenant = Tenant.objects.create(org=org, name="One", slug="one")
        self.provider = IdentityProvider.objects.create(
            name="ADFS", slug=SLUG, protocol="saml", enabled=True,
            saml_idp_entity_id=IDP_ENTITY, saml_idp_sso_url="https://idp.example/sso",
            saml_idp_x509=cert.decode(), claim_email="email", claim_username="email",
            jit_provisioning=True, default_tenant=tenant)
        for name, value in (("_base_url", BASE), ("_acs_uri", ACS)):
            patcher = mock.patch(f"auth_api.sso_api.{name}", return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self, browser):
        before = set(SamlLoginState.objects.values_list("pk", flat=True))
        self.assertEqual(browser.get(f"/api/auth/sso/{SLUG}/login/").status_code, 302)
        return (set(SamlLoginState.objects.values_list("pk", flat=True)) - before).pop()

    def answer(self, request_id):
        """The provider's POST, which brings no cookie; where it sends on to."""
        signed = _signed_response(self.key, self.cert, request_id=request_id)
        poster = Client(enforce_csrf_checks=True)
        r = poster.post(f"/api/auth/sso/{SLUG}/acs/", {"SAMLResponse": signed},
                        HTTP_ORIGIN="https://idp.example")
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("_auth_user_id", poster.session)
        self.assertNotIn("sessionid", r.cookies)
        return r["Location"]

    def signed_in(self, browser):
        return "_auth_user_id" in browser.session

    def test_the_browser_that_asked(self):
        mine = Client()
        to = self.answer(self.start(mine))
        r = mine.get(to)
        self.assertEqual(r["Location"], "/")
        self.assertTrue(self.signed_in(mine))
        # The ticket is used up, also in the same browser.
        mine.logout()
        self.assertIn("sso_error=", mine.get(to)["Location"])
        self.assertFalse(self.signed_in(mine))

    def test_another_browser(self):
        to = self.answer(self.start(Client()))
        for other in (Client(), Client()):
            self.start(other)  # also with a sign-in of its own under way
            self.assertIn("sso_error=", other.get(to)["Location"])
            self.assertFalse(self.signed_in(other))

    def test_two_tabs(self):
        mine = Client()
        first, _second = self.start(mine), self.start(mine)
        mine.get(self.answer(first))
        self.assertTrue(self.signed_in(mine))

    def test_a_made_up_or_old_ticket(self):
        mine = Client()
        request_id = self.start(mine)
        self.assertIn("sso_error=", mine.get(f"/api/auth/sso/{SLUG}/finish/?ticket=x")["Location"])
        to = self.answer(request_id)
        with mock.patch("auth_api.sso_api.SAML_TICKET_SECONDS", -1):
            self.assertIn("sso_error=", mine.get(to)["Location"])
        self.assertFalse(self.signed_in(mine))

    def test_an_account_switched_off_meanwhile(self):
        mine = Client()
        to = self.answer(self.start(mine))
        User.objects.update(is_active=False)
        self.assertIn("disabled", mine.get(to)["Location"])
        self.assertFalse(self.signed_in(mine))


class SamlMetadataTests(TestCase):
    def test_parses_entity_sso_and_signing_certs(self):
        import base64 as _b64
        from unittest import mock

        from . import saml as saml_mod

        _, cert_pem = _self_signed()
        cert_b64 = _b64.b64encode(
            x509.load_pem_x509_certificate(cert_pem).public_bytes(
                serialization.Encoding.DER
            )
        ).decode()
        md_xml = f"""<?xml version="1.0"?>
<EntityDescriptor xmlns="urn:oasis:names:tc:SAML:2.0:metadata"
    xmlns:ds="http://www.w3.org/2000/09/xmldsig#"
    entityID="https://idp.example/entity">
  <IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
    <KeyDescriptor use="signing">
      <ds:KeyInfo><ds:X509Data><ds:X509Certificate>{cert_b64}</ds:X509Certificate></ds:X509Data></ds:KeyInfo>
    </KeyDescriptor>
    <SingleSignOnService
      Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"
      Location="https://idp.example/sso"/>
  </IDPSSODescriptor>
</EntityDescriptor>""".encode()

        fake = mock.Mock(content=md_xml)
        fake.raise_for_status = mock.Mock()
        with mock.patch.object(saml_mod.requests, "get", return_value=fake):
            md = saml_mod.fetch_idp_metadata(
                "https://idp.example/meta", use_cache=False
            )
        self.assertEqual(md["entity_id"], "https://idp.example/entity")
        self.assertEqual(md["sso_url"], "https://idp.example/sso")
        self.assertEqual(len(md["certs"]), 1)
        self.assertIn("BEGIN CERTIFICATE", md["certs"][0])

    def test_metadata_without_signing_cert_raises(self):
        from unittest import mock

        from . import saml as saml_mod

        md_xml = b"""<?xml version="1.0"?>
<EntityDescriptor xmlns="urn:oasis:names:tc:SAML:2.0:metadata"
    entityID="https://idp.example/entity">
  <IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
    <SingleSignOnService
      Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"
      Location="https://idp.example/sso"/>
  </IDPSSODescriptor>
</EntityDescriptor>"""
        fake = mock.Mock(content=md_xml)
        fake.raise_for_status = mock.Mock()
        with mock.patch.object(saml_mod.requests, "get", return_value=fake):
            with self.assertRaises(SamlError):
                saml_mod.fetch_idp_metadata(
                    "https://idp.example/meta", use_cache=False
                )
