from pathlib import Path
import unittest

from courses.providers import CourseBookJSONProvider


class CourseBookJSONProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fixture = Path(__file__).parent / "fixtures" / "mock_coursebook_export.json"
        cls.provider = CourseBookJSONProvider(cls.fixture)

    def test_returns_unique_courses_for_term(self):
        courses = self.provider.get_courses(term="26f")

        self.assertEqual(len(courses), 1)
        self.assertEqual(courses[0].code, "CS 3300")
        self.assertEqual(courses[0].title, "Software Engineering Foundations")

    def test_filters_sections_without_provider_specific_callers(self):
        sections = self.provider.get_sections(
            term="26f", course_prefix="cs", course_number="3300"
        )

        self.assertEqual([section.section for section in sections], ["001", "002"])
        self.assertEqual(sections[0].instructor_names, ("Taylor Morgan",))
        self.assertEqual(sections[0].times, "10:00 AM - 11:15 AM")
        self.assertEqual(sections[0].modality, "")
        self.assertEqual(sections[0].activity_type, "Lecture")

    def test_returns_teaching_history_for_fictional_faculty(self):
        history = self.provider.get_faculty_teaching_history("taylor morgan")

        self.assertEqual(len(history), 2)
        self.assertEqual([item.term for item in history], ["26f", "26s"])
        self.assertEqual({item.course.code for item in history}, {"CS 3300", "CS 4400"})

    def test_ignores_empty_instructor_name(self):
        self.assertEqual(self.provider.get_faculty_teaching_history(""), ())
