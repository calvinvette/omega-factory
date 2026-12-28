# Run by gitlab-rails runner inside the dedicated Factory GitLab. Credentials arrive on stdin.
config = JSON.parse(STDIN.read)
root = User.find_by!(username: 'root')
raise 'Factory administrator unavailable' unless root.admin?
Current.organization = root.namespace.organization unless Current.organization_assigned

path = 'factory-demo'
description = 'Omega Factory integration fixture'
project = Project.find_by_full_path("root/#{path}")
unless project
  project = Projects::CreateService.new(root, name: path, path: path, description: description,
    namespace_id: root.namespace_id, visibility_level: Gitlab::VisibilityLevel::PRIVATE,
    default_branch: 'main').execute
  raise 'Project creation returned no object' unless project
  raise "Project creation failed: #{project.errors.full_messages.join(', ')}" unless project.persisted?
  project.project_feature.update!(builds_access_level: ProjectFeature::DISABLED)
end
unless project.private? && project.creator_id == root.id && project.description == description
  raise 'Refusing to take over a pre-existing project'
end

if project.empty_repo?
  marker = { apiVersion: 'v1', kind: 'ConfigMap', metadata: { name: 'factory-evidence' },
             data: { message: 'Omega Factory synthetic integration candidate' } }
  project.repository.commit_files(root, branch_name: 'main', message: 'Seed the Factory integration candidate', actions: [
    { action: :create, file_path: 'README.md', content: "# Factory demo\n\nEdit the message in gitops/marker.json to verify a new candidate. Argo CD sync is manual.\n" },
    { action: :create, file_path: 'gitops/marker.json', content: JSON.pretty_generate(marker) + "\n" }
  ])
  project.reload
end

{ 'factory-jenkins' => 'GITLAB_READ_TOKEN', 'factory-argo' => 'GITLAB_ARGO_TOKEN' }.each do |name, key|
  token = project.deploy_tokens.active.find_by(name: name)
  unless token
    token = project.deploy_tokens.build(name: name, username: name, project_id: project.id,
      creator_id: root.id, deploy_token_type: :project_type, read_repository: true)
    token.set_token(config.fetch(key))
    token.save!
  end
  unless token.token == config.fetch(key) && token.username == name && token.read_repository &&
    DeployToken::AVAILABLE_SCOPES.reject { |scope| scope == :read_repository }.none? { |scope| token[scope] }
    raise 'Project reader configuration differs from Factory credentials'
  end
end

# Permit only the internal Jenkins listener as a new private destination.
settings = ApplicationSetting.current
allowed = Array(settings.outbound_local_requests_whitelist) | ['jenkins:8080']
settings.update!(outbound_local_requests_whitelist: allowed, signup_enabled: false)
Gitlab::CurrentSettings.expire_current_application_settings
url = 'http://jenkins:8080/generic-webhook-trigger/invoke'
name = 'Omega Factory verification'
hook = project.hooks.find_or_initialize_by(name: name)
raise 'Unexpected webhook destination' if hook.persisted? && hook.url != url
hook.assign_attributes(url: url, token: config.fetch('GITLAB_WEBHOOK_TOKEN'),
                       push_events: true, push_events_branch_filter: 'main',
                       merge_requests_events: false, tag_push_events: false)
hook.save!
sha = project.repository.commit('main').id
if config['last_verified'] != sha
  result = TestHooks::ProjectService.new(hook, root, 'push_events').execute
  raise 'GitLab push test was not delivered to Jenkins' unless result.success?
end
puts "FACTORY_REVISION=#{sha}"
