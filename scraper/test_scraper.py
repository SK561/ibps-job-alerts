#!/usr/bin/env python3
"""Offline unit tests for the IBPS scraper, categorizer, deduplicator, and RSS builder."""

import unittest
import xml.etree.ElementTree as ET

from fetch_ibps import (
    detect_category,
    detect_crp_cycle,
    detect_exam,
    extract_date,
    extract_vacancies,
    generate_rss_xml,
    merge_updates,
    parse_google_news_rss,
    parse_ibps_html,
)

SAMPLE_IBPS_HTML = """
<!DOCTYPE html>
<html>
<body>
  <nav>
    <a href="/index.php/overview/">Overview</a>
    <a href="/index.php/crp-po-mt/">CRP PO/MT</a>
    <a href="/index.php/crp-rrbs-xv/">CRP RRBs-XV</a>
  </nav>
  <marquee>
    <a href="https://ibpsreg.ibps.in/csaxvijul26/">
      Scores of Online Preliminary Examination for CRP-CSA-XVI (23.12.2026) [NEW]
    </a>
    <a href="/wp-content/uploads/Corrigendum_CRP_CSA_XVI_23.12.26.pdf">
      Corrigendum: Indicative Vacancies Revised to 14,353 Posts under CRP-CSA-XVI
    </a>
  </marquee>
  <main>
    <ul>
      <li>
        <a href="https://ibpsreg.ibps.in/crppoxvijun26/">
          Click here to download Interview Call Letter for CRP-PO/MT-XVI (03 Dec 2026)
        </a>
      </li>
      <li>
        <a href="/wp-content/uploads/Fraud_Alert_Notice_27.04.2026.pdf">
          Caution Notice regarding Fake Websites misusing IBPS logo dated 27-04-2026
        </a>
      </li>
      <li><a href="/contact/">Contact Us</a></li>
      <li><a href="javascript:void(0)">Home</a></li>
    </ul>
  </main>
  <footer>
    <a href="/privacy-policy/">Privacy Policy</a>
  </footer>
</body>
</html>
"""

SAMPLE_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <item>
      <title>IBPS RRB PO Prelims Scorecard 2026 Released at ibps.in - PracticeMock</title>
      <link>https://news.example.com/ibps-rrb-po-scorecard-2026</link>
      <pubDate>Fri, 18 Dec 2026 06:30:00 GMT</pubDate>
      <source url="https://news.example.com">PracticeMock</source>
    </item>
    <item>
      <title>Unrelated SSC CGL News - NewsSite</title>
      <link>https://news.example.com/ssc</link>
      <pubDate>Fri, 18 Dec 2026 06:30:00 GMT</pubDate>
      <source url="https://news.example.com">NewsSite</source>
    </item>
  </channel>
</rss>
"""


class TestIbpsScraper(unittest.TestCase):
    def test_extract_date_formats(self):
        self.assertEqual(extract_date("Notice dated 23.12.2026 released"), "2026-12-23")
        self.assertEqual(extract_date("Update on 18 December 2026"), "2026-12-18")
        self.assertEqual(extract_date("Posted December 3, 2026"), "2026-12-03")
        self.assertEqual(extract_date("PDF", "https://ibps.in/wp-content/uploads/Corrigendum_11.6.24.pdf"), "2024-06-11")
        self.assertIsNone(extract_date("No date here at all"))

    def test_detect_category(self):
        self.assertEqual(detect_category("Scores of Online Preliminary Exam for CRP-CSA-XVI"), "results")
        self.assertEqual(detect_category("Download Interview Call Letter for CRP-PO/MT-XVI"), "admit-card")
        self.assertEqual(detect_category("Indicative Vacancies Revised to 14,353 Posts"), "latest-jobs")
        self.assertEqual(detect_category("Caution Notice against Fake Websites"), "important-notices")
        self.assertEqual(detect_category("IBPS Tentative Calendar 2026-27"), "important-notices")

    def test_detect_exam_and_cycle(self):
        self.assertEqual(detect_exam("CRP-CSA-XVI Customer Service Associate"), "Clerk / CSA")
        self.assertEqual(detect_exam("CRP-RRBs-XV Officer Scale-I Result"), "RRB")
        self.assertEqual(detect_exam("CRP-PO/MT-XVI Interview Call Letter"), "PO / MT")
        self.assertEqual(detect_exam("CRP-SPL-XVI Specialist Officers"), "SO")
        self.assertEqual(detect_crp_cycle("Notice for CRP-CSA-XVI Main Exam"), "CRP-CSA-XVI")
        self.assertEqual(extract_vacancies("Revised to 14,353 Posts under CSA"), "14,353")

    def test_parse_ibps_html_and_discovery(self):
        updates, discovered = parse_ibps_html(
            SAMPLE_IBPS_HTML,
            "https://www.ibps.in/",
            scraped_at="2026-12-25T04:00:00Z",
        )
        self.assertEqual(len(updates), 4)
        self.assertIn("https://www.ibps.in/index.php/crp-rrbs-xv/", discovered)
        self.assertIn("https://www.ibps.in/index.php/crp-po-mt/", discovered)

        by_cat = {u["category"]: u for u in updates}
        self.assertIn("results", by_cat)
        self.assertIn("latest-jobs", by_cat)
        self.assertIn("admit-card", by_cat)
        self.assertIn("important-notices", by_cat)

        self.assertEqual(by_cat["results"]["published_date"], "2026-12-23")
        self.assertEqual(by_cat["latest-jobs"]["vacancies"], "14,353")
        self.assertTrue(by_cat["latest-jobs"]["url"].startswith("https://www.ibps.in/"))
        self.assertTrue(all(u["verified"] for u in updates))

    def test_parse_google_news_rss(self):
        items = parse_google_news_rss(SAMPLE_RSS_XML, scraped_at="2026-12-25T04:00:00Z")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["category"], "results")
        self.assertEqual(items[0]["exam"], "RRB")
        self.assertEqual(items[0]["published_date"], "2026-12-18")
        self.assertFalse(items[0]["verified"])
        self.assertEqual(items[0]["source_type"], "press_alert")

    def test_merge_deduplication_and_upgrade(self):
        existing = [
            {
                "id": "press-1",
                "title": "Scores of Online Preliminary Examination for CRP-CSA-XVI",
                "url": "https://news.example.com/scorecard",
                "category": "results",
                "exam": "Clerk / CSA",
                "published_date": "2026-12-23",
                "first_seen": "2026-12-23T10:00:00Z",
                "last_seen": "2026-12-23T10:00:00Z",
                "source": "News",
                "source_type": "press_alert",
                "link_type": "News",
                "verified": False,
            }
        ]
        incoming = [
            {
                "id": "official-1",
                "title": "Scores of Online Preliminary Examination for CRP-CSA-XVI",
                "url": "https://ibpsreg.ibps.in/csaxvijul26/",
                "category": "results",
                "exam": "Clerk / CSA",
                "published_date": "2026-12-23",
                "first_seen": "2026-12-23T12:00:00Z",
                "last_seen": "2026-12-23T12:00:00Z",
                "source": "ibpsreg.ibps.in",
                "source_type": "official",
                "link_type": "Portal",
                "verified": True,
            },
            {
                "id": "brand-new",
                "title": "IBPS Calendar 2027-28 Released",
                "url": "https://www.ibps.in/wp-content/uploads/calendar_2027.pdf",
                "category": "important-notices",
                "exam": "Other / General",
                "published_date": "2026-12-25",
                "first_seen": "2026-12-25T04:00:00Z",
                "last_seen": "2026-12-25T04:00:00Z",
                "source": "ibps.in",
                "source_type": "official",
                "link_type": "PDF",
                "verified": True,
            },
        ]
        merged, new_items = merge_updates(existing, incoming)
        self.assertEqual(len(merged), 2)
        self.assertEqual(len(new_items), 1)
        self.assertEqual(new_items[0]["id"], "brand-new")

        upgraded = [m for m in merged if "Score" in m["title"]][0]
        self.assertTrue(upgraded["verified"])
        self.assertEqual(upgraded["url"], "https://ibpsreg.ibps.in/csaxvijul26/")
        # Preserves original first_seen timestamp
        self.assertEqual(upgraded["first_seen"], "2026-12-23T10:00:00Z")

    def test_generate_rss_xml_valid(self):
        updates, _ = parse_ibps_html(SAMPLE_IBPS_HTML, "https://www.ibps.in/", "2026-12-25T04:00:00Z")
        xml_str = generate_rss_xml(updates, site_url="https://example.github.io/ibps-job-alerts/")
        root = ET.fromstring(xml_str)
        items = root.findall("./channel/item")
        self.assertEqual(len(items), 4)


if __name__ == "__main__":
    unittest.main()
