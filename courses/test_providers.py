from pathlib import Path
import unittest

from courses.providers import CourseBookJSONProvider, SectionBatchProvider
from courses.providers.nebula import NebulaAPIClient, NebulaCourseDataProvider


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

    def test_accepts_direct_modality_when_instruction_mode_is_absent(self):
        provider = CourseBookJSONProvider.from_rows([
            {
                "section_address": "cs4485.001.26f", "course_prefix": "CS",
                "course_number": "4485", "section": "001", "term": "26f",
                "title": "Assessment Project", "modality": "In Person",
                "enrollment_status": "Open",
            }
        ])

        section = provider.get_sections()[0]
        self.assertEqual(section.modality, "In Person")
        self.assertEqual(section.enrollment_status, "Open")


class NebulaCourseDataProviderTests(unittest.TestCase):
    def setUp(self):
        self.responses = {
            "/course": {"data": [{"id": "course-1", "subject_prefix": "CS", "course_number": "4485", "title": "Assessment Project", "department": "computer_science", "school": "ecs", "term": "26f"}]},
            "/section": {"data": [{"id": "section-1", "section": "001", "class_number": "90001", "instructors": [{"name": "Taylor Morgan"}], "term": "26f", "days": "Tuesday", "times": "10:00 - 11:15", "location": "ECSW 1.315", "course": {"id": "course-1", "subject_prefix": "CS", "course_number": "4485", "title": "Assessment Project", "department": "computer_science", "school": "ecs"}}]},
        }

        class FakeClient:
            def __init__(self, responses):
                self.responses = responses
                self.calls = []

            def get_json(self, path, query=None):
                self.calls.append((path, query))
                return self.responses[path]

        self.client = FakeClient(self.responses)
        self.provider = NebulaCourseDataProvider(self.client)

    def test_maps_nebula_courses_to_internal_records(self):
        courses = self.provider.get_courses(term="26f")

        self.assertEqual(len(courses), 1)
        self.assertEqual(courses[0].code, "CS 4485")
        self.assertEqual(self.client.calls[0], ("/course", {"term": "26f"}))

    def test_maps_nebula_sections_and_teaching_history(self):
        sections = self.provider.get_sections(term="26f", course_prefix="CS")

        self.assertEqual(sections[0].instructor_names, ("Taylor Morgan",))
        self.assertEqual(sections[0].course.code, "CS 4485")

        history = self.provider.get_faculty_teaching_history("taylor morgan")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].section, "001")


class SectionBatchProviderTests(unittest.TestCase):
    def test_keeps_a_reviewed_term_bounded_for_the_importer(self):
        class FakeProvider:
            def get_json(self, path, query=None):
                return {"data": [
                    {
                        "id": "section-1", "section": "001", "term": "26f",
                        "course": {"id": "course-1", "subject_prefix": "CS", "course_number": "4485", "title": "Assessment Project"},
                    },
                    {
                        "id": "section-2", "section": "001", "term": "27s",
                        "course": {"id": "course-2", "subject_prefix": "CS", "course_number": "4485", "title": "Assessment Project"},
                    },
                ]}

        provider = NebulaCourseDataProvider(FakeProvider())
        batch = SectionBatchProvider(provider.get_sections(term="26f"))

        self.assertEqual([section.course.term for section in batch.get_sections()], ["26f"])
        self.assertEqual([course.term for course in batch.get_courses()], ["26f"])
