"""Run in the Plane API container. Grant a non-interactive guest access to FACT only."""
import sys

from django.db import transaction
from plane.db.models import APIToken, Project, ProjectMember, User, WorkspaceMember


@transaction.atomic
def setup(token):
    project = Project.objects.get(identifier='FACT', workspace__slug='omega')
    email = 'factory-evidence@omega.invalid'
    user = User.objects.filter(email=email).first()
    if user is None:
        user = User.objects.create_user(username='factory-evidence', email=email, password=None,
                                        first_name='Evidence', display_name='Factory evidence',
                                        is_email_verified=True, is_active=True)
        user.set_unusable_password()
        user.save()
    if (user.username != 'factory-evidence' or user.has_usable_password() or user.is_superuser
            or user.is_staff or not user.is_active):
        raise ValueError('Refusing to reuse an interactive Plane account')
    for model, scope in [(WorkspaceMember, {}), (ProjectMember, {'project': project})]:
        membership, _ = model.objects.get_or_create(workspace=project.workspace, member=user,
                                                    defaults={'role': 5, 'is_active': True}, **scope)
        if membership.role != 5 or not membership.is_active or model.objects.filter(member=user).count() != 1:
            raise ValueError('Expected only the Factory evidence guest membership')
    # Default guests can only see their own work. Never broaden another guest's access.
    if not project.guest_view_all_features:
        if ProjectMember.objects.filter(project=project, role=5).exclude(member=user).exists():
            raise ValueError('Configure guest visibility for the FACT project explicitly')
        project.guest_view_all_features = True
        project.save(update_fields=['guest_view_all_features'])
    key, _ = APIToken.objects.get_or_create(user=user, workspace=project.workspace, label='Factory evidence',
                                            defaults={'token': 'plane_api_' + token, 'is_active': True})
    if not key.is_active or key.token != 'plane_api_' + token:
        raise ValueError('Plane reader token mismatch')
    print('FACTORY_PROJECT=' + str(project.id))


setup(sys.stdin.read().strip())
