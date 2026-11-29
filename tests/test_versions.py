import unittest

from scripturebot.versions import (
    VERSION_SUPPORTED_BOOK_SLUGS,
    LanguageCode,
    ScriptureSystemId,
    Version,
    VersionProvider,
    format_language_group,
    get_scripture_system,
    get_version,
    normalize_language_code,
    register_runtime_version,
    resolve_version_code,
    unregister_runtime_version,
)


class LanguageGroupTests(unittest.TestCase):
    def test_language_codes_are_normalized_from_iso_and_bcp_47(self):
        self.assertEqual(LanguageCode.EN, normalize_language_code("eng-US"))
        self.assertEqual(LanguageCode.ARB, normalize_language_code("arb-Arab"))
        self.assertEqual(LanguageCode.CMN, normalize_language_code("cmn"))
        self.assertEqual(LanguageCode.HE, normalize_language_code("iw"))
        self.assertEqual(LanguageCode.JRB, normalize_language_code("jrb-Arab"))
        self.assertEqual(LanguageCode.SMP, normalize_language_code("SMP"))
        self.assertEqual(LanguageCode.FIL, normalize_language_code("tl"))
        self.assertEqual(LanguageCode.FIL, normalize_language_code("fil"))
        self.assertEqual(LanguageCode.TW, normalize_language_code("twi"))
        self.assertEqual(LanguageCode.AK, normalize_language_code("ak"))
        self.assertEqual(
            format_language_group(LanguageCode.EN), format_language_group("eng-US")
        )
        self.assertEqual(
            get_scripture_system(ScriptureSystemId.BIBLE).get_versions_for_language(
                LanguageCode.EN
            ),
            get_scripture_system(ScriptureSystemId.BIBLE).get_versions_for_language(
                "eng-US"
            ),
        )

    def test_youversion_english_versions_are_registered(self):
        codes = {
            "BSB",
            "CPDV",
            "EASY",
            "FBV",
            "LSV",
            "NASB1995",
            "PEV",
            "TCENT",
            "TPT",
            "WMB",
            "WMBBE",
        }

        for code in codes:
            with self.subTest(code=code):
                version = get_version(code)
                self.assertIsNotNone(version)
                assert version is not None
                self.assertEqual(VersionProvider.BIBLE_COM, version.provider)

    def test_youversion_aliases_resolve_to_existing_gateway_versions(self):
        aliases = {
            "AMP": "AMP",
            "ASV": "ASV",
            "NIrV": "NIRV",
            "NASB2020": "NASB",
            "NIV11": "NIV",
            "NIVUK11": "NIVUK",
            "TOJB2011": "OJB",
            "engWEBUS": "WEB",
            "enggnv": "GNV",
        }

        for alias, expected in aliases.items():
            with self.subTest(alias=alias):
                self.assertEqual(expected, resolve_version_code(alias))
                version = get_version(alias)
                self.assertIsNotNone(version)
                assert version is not None
                self.assertEqual(VersionProvider.BIBLE_GATEWAY, version.provider)

    def test_youversion_partial_edition_book_scopes_match_api_metadata(self):
        self.assertIn("2maccabees", VERSION_SUPPORTED_BOOK_SLUGS["CPDV"])
        self.assertNotIn("susanna", VERSION_SUPPORTED_BOOK_SLUGS["CPDV"])

        self.assertIn("genesis", VERSION_SUPPORTED_BOOK_SLUGS["PEV"])
        self.assertIn("1corinthians", VERSION_SUPPORTED_BOOK_SLUGS["PEV"])
        self.assertNotIn("2corinthians", VERSION_SUPPORTED_BOOK_SLUGS["PEV"])
        self.assertNotIn("revelation", VERSION_SUPPORTED_BOOK_SLUGS["PEV"])

        self.assertIn("matthew", VERSION_SUPPORTED_BOOK_SLUGS["TCENT"])
        self.assertIn("revelation", VERSION_SUPPORTED_BOOK_SLUGS["TCENT"])
        self.assertNotIn("genesis", VERSION_SUPPORTED_BOOK_SLUGS["TCENT"])

        self.assertIn("genesis", VERSION_SUPPORTED_BOOK_SLUGS["TPT"])
        self.assertIn("revelation", VERSION_SUPPORTED_BOOK_SLUGS["TPT"])
        self.assertNotIn("exodus", VERSION_SUPPORTED_BOOK_SLUGS["TPT"])

    def test_notable_hebrew_christian_versions_are_registered(self):
        self.assertEqual("HHH", resolve_version_code("HD"))
        hhh = get_version("HD")
        self.assertIsNotNone(hhh)
        assert hhh is not None
        self.assertEqual(VersionProvider.BIBLE_GATEWAY, hhh.provider)
        self.assertEqual(
            frozenset(VERSION_SUPPORTED_BOOK_SLUGS["TCENT"]),
            VERSION_SUPPORTED_BOOK_SLUGS["HHH"],
        )

        for code in ("MHNT2020", "HDEL", "HMOD"):
            with self.subTest(code=code):
                version = get_version(code)
                self.assertIsNotNone(version)
                assert version is not None
                self.assertEqual(VersionProvider.BIBLE_COM, version.provider)

        self.assertEqual("HDEL", resolve_version_code("DELITZSCH"))
        self.assertEqual("HDEL", resolve_version_code("תנ״ך ודליטש"))
        self.assertEqual("HMOD", resolve_version_code("תנ״ך ומודרני"))
        self.assertNotIn("genesis", VERSION_SUPPORTED_BOOK_SLUGS["MHNT2020"])
        self.assertIn("matthew", VERSION_SUPPORTED_BOOK_SLUGS["MHNT2020"])
        self.assertIn("genesis", VERSION_SUPPORTED_BOOK_SLUGS["HDEL"])
        self.assertIn("revelation", VERSION_SUPPORTED_BOOK_SLUGS["HMOD"])

    def test_tafsir_rasag_is_judeo_arabic_torah(self):
        system = get_scripture_system(ScriptureSystemId.BIBLE)
        label = format_language_group(LanguageCode.JRB)

        self.assertIn(label, system.language_group_labels)
        self.assertEqual(
            ("Tafsir Rasag (RASAG)",),
            system.get_versions_for_language(LanguageCode.JRB),
        )
        self.assertEqual("RASAG", resolve_version_code("Tafsir Rasag"))
        self.assertEqual("RASAG", resolve_version_code("Saadia Gaon"))

        version = get_version("RASAG")
        self.assertIsNotNone(version)
        assert version is not None
        self.assertEqual(
            frozenset({"genesis", "exodus", "leviticus", "numbers", "deuteronomy"}),
            version.supported_book_slugs,
        )

    def test_targum_onqelos_is_jewish_babylonian_aramaic_torah(self):
        system = get_scripture_system(ScriptureSystemId.BIBLE)
        label = format_language_group(LanguageCode.TMR)

        self.assertIn(label, system.language_group_labels)
        self.assertEqual(
            ("Targum Onqelos, vocalized according to the Yemenite Taj (ONQELOS)",),
            system.get_versions_for_language(LanguageCode.TMR),
        )
        self.assertEqual("ONQELOS", resolve_version_code("ONQ"))
        self.assertEqual("ONQELOS", resolve_version_code("ONKELOS"))
        self.assertEqual("ONQELOS", resolve_version_code("Targum Onkelos"))
        self.assertEqual("ONQELOS", resolve_version_code("Targum Onqelos"))

        version = get_version("ONKELOS")
        self.assertIsNotNone(version)
        assert version is not None
        self.assertEqual("ONQELOS", version.code)
        self.assertEqual(
            frozenset({"genesis", "exodus", "leviticus", "numbers", "deuteronomy"}),
            version.supported_book_slugs,
        )

    def test_language_appears_only_while_it_has_a_version(self):
        label = format_language_group(LanguageCode.GEZ)
        version = Version.local(
            "Synthetic Geʿez Bible",
            "TESTGEZ",
            frozenset({"genesis"}),
        )

        system = get_scripture_system(ScriptureSystemId.BIBLE)
        self.assertNotIn(label, system.language_group_labels)
        self.assertIsNone(system.resolve_language_group(label))
        self.assertIsNone(system.get_versions_for_language(LanguageCode.GEZ))

        register_runtime_version(
            ScriptureSystemId.BIBLE,
            LanguageCode.GEZ,
            version,
        )
        try:
            system = get_scripture_system(ScriptureSystemId.BIBLE)
            self.assertIn(label, system.language_group_labels)
            self.assertEqual(LanguageCode.GEZ, system.resolve_language_group(label))
            self.assertEqual(
                ("Synthetic Geʿez Bible (TESTGEZ)",),
                system.get_versions_for_language(LanguageCode.GEZ),
            )
        finally:
            unregister_runtime_version(ScriptureSystemId.BIBLE, version.code)

        system = get_scripture_system(ScriptureSystemId.BIBLE)
        self.assertNotIn(label, system.language_group_labels)
        self.assertIsNone(system.resolve_language_group(label))
        self.assertIsNone(system.get_versions_for_language(LanguageCode.GEZ))
