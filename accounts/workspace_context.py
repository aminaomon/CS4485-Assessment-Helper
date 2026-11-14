from django.urls import reverse

from . import roles
from .faculty_link import FacultyLinkError, get_faculty_for_user
from .models import WorkflowNotification


def workspace_context(request):
    if not request.user.is_authenticated:
        return {}
    name = request.user.get_full_name().strip() or request.user.get_username()
    if roles.has_role(request.user, roles.ADMINISTRATOR):
        label, prefix = "ADMINISTRATION", "admin"
        entries = [("Dashboard", "admin_dashboard"), ("Faculty", "admin_faculty"), ("Courses & sections", "admin_courses"), ("Users & roles", "admin_accounts"), ("Data imports", "admin_imports")]
    elif roles.has_role(request.user, roles.ASSESSMENT_COMMITTEE):
        label, prefix = "ASSESSMENT COMMITTEE", "committee"
        entries = [("Overview", "committee_dashboard"), ("Evaluation cycles", "committee_cycles"), ("Faculty members", "committee_faculty"), ("Observer assignments", "committee_assignments"), ("Reports", "committee_reports"), ("Faculty alerts", "committee_alerts")]
    else:
        label, prefix, entries = "FACULTY WORKSPACE", "faculty", []
        try:
            name = get_faculty_for_user(request.user).display_name
        except FacultyLinkError:
            pass
    pending_offer_count = 0
    if prefix == "faculty":
        from observations.models import ObserverOffer
        try:
            pending_offer_count = ObserverOffer.objects.filter(
                candidate=get_faculty_for_user(request.user), status=ObserverOffer.Status.PENDING,
            ).count()
        except FacultyLinkError:
            pending_offer_count = 0
    open_alerts = 0
    own_faculty = None
    if prefix == "committee":
        from evaluations.authorization import own_faculty_id
        from .models import CommitteeAlert
        open_alerts = CommitteeAlert.objects.filter(status=CommitteeAlert.Status.OPEN).count()
        own_faculty = own_faculty_id(request.user)  # Committee members who are also faculty can't act on their own records.
    return {
        "committee_open_alerts": open_alerts,
        "committee_own_faculty_id": own_faculty,
        "pending_offer_count": pending_offer_count,
        "unread_notice_count": WorkflowNotification.objects.filter(recipient=request.user, read_at__isnull=True).count(),
        "workspace_name": name, "workspace_initials": "".join(part[0] for part in name.split()[:2]).upper(),
        "workspace_label": label, "workspace_role": prefix,
        "workspace_shell": "accounts/faculty_base.html" if prefix == "faculty" else "accounts/management_base.html",
        "workspace_navigation": [{"label": text, "url": reverse("accounts:" + route), "active": request.resolver_match and request.resolver_match.url_name == route} for text, route in entries],
    }
