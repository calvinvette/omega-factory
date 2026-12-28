"""Executed with Plane Community's manage.py shell. Private settings come from stdin."""
import json
import sys

from django.core.cache import cache
from django.db import transaction
from plane.db.models import (APIToken, DEFAULT_STATES, Profile, Project, ProjectIdentifier, ProjectMember,
                             State, User, Workspace, WorkspaceMember)
from plane.license.models import Instance, InstanceAdmin, InstanceConfiguration


def account(email, username, label, password):
    existing = User.objects.filter(email=email).first()
    if existing:
        if existing.username != username or not existing.check_password(password):
            raise ValueError('Refusing to take over an existing Plane account')
        return existing
    return User.objects.create_user(username=username, email=email, password=password,
                                    first_name=label, display_name=label, is_email_verified=True,
                                    is_password_autoset=False, is_active=True)


@transaction.atomic
def configure(config):
    instance = Instance.objects.select_for_update().get()
    owner = account(config['PLANE_ADMIN_EMAIL'], 'factory-operator', 'Factory operator', config['PLANE_ADMIN_PASSWORD'])
    bot = account('jenkins@factory.example.org', 'factory-jenkins', 'Jenkins', config['PLANE_BOT_PASSWORD'])
    if not bot.is_active or bot.is_staff or bot.is_superuser or InstanceAdmin.objects.filter(user=bot).exists():
        raise ValueError('Unexpected Plane CI account privileges or state')
    if instance.is_setup_done and not InstanceAdmin.objects.filter(instance=instance, user=owner).exists():
        raise ValueError('Refusing to take over an existing Plane installation')
    InstanceAdmin.objects.get_or_create(instance=instance, user=owner, defaults={'role': 20, 'is_verified': True})
    instance.is_setup_done = True
    instance.is_signup_screen_visited = True
    instance.is_telemetry_enabled = False
    instance.save()
    for key, value in [('ENABLE_SIGNUP', '0'), ('ENABLE_EMAIL_PASSWORD', '1')]:
        InstanceConfiguration.objects.filter(key=key).update(value=value)
    workspace, _ = Workspace.objects.get_or_create(slug='omega', defaults={'name': 'Omega', 'owner': owner})
    if workspace.owner_id != owner.id:
        raise ValueError('Unexpected owner of Plane workspace')
    project, created = Project.objects.get_or_create(workspace=workspace, identifier='FACT', defaults={
        'name': 'Factory', 'network': 0, 'created_by': owner, 'project_lead': owner,
    })
    if created:
        ProjectIdentifier.objects.get_or_create(project=project, workspace=workspace, name='FACT')
        State.objects.bulk_create([State(project=project, workspace=workspace, created_by=owner,
                                         name=s['name'], group=s['group'], sequence=s['sequence'],
                                         color=s['color'], default=s.get('default', False)) for s in DEFAULT_STATES])
    for user, role in [(owner, 20), (bot, 15)]:
        profile, _ = Profile.objects.get_or_create(user=user)
        if not profile.is_onboarded:
            profile.last_workspace_id = workspace.id
            profile.is_onboarded = True
            profile.save()
        workspace_member, _ = WorkspaceMember.objects.get_or_create(
            workspace=workspace, member=user, defaults={'role': role})
        project_member, _ = ProjectMember.objects.get_or_create(
            project=project, workspace=workspace, member=user, defaults={'role': role})
        if any(m.role != role or not m.is_active for m in (workspace_member, project_member)):
            raise ValueError('Unexpected Plane workspace or project membership')
    key = 'plane_api_' + config['PLANE_API_TOKEN']
    token, _ = APIToken.objects.get_or_create(user=bot, label='Factory CI', defaults={
        'token': key, 'workspace': workspace, 'user_type': 1, 'description': 'Create candidate review items',
    })
    if token.token != key or not token.is_active or token.workspace_id != workspace.id:
        raise ValueError('Plane CI token differs from the managed credential')


configure(json.load(sys.stdin))
# The public first-run screen is cached for two hours by Plane.
cache.delete('/api/instances/')
