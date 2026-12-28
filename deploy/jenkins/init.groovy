import com.cloudbees.plugins.credentials.CredentialsScope
import com.cloudbees.plugins.credentials.SystemCredentialsProvider
import com.cloudbees.plugins.credentials.domains.Domain
import hudson.model.FreeStyleProject
import hudson.tasks.ArtifactArchiver
import hudson.tasks.LogRotator
import hudson.tasks.Shell
import hudson.util.Secret
import org.jenkinsci.plugins.gwt.GenericTrigger
import org.jenkinsci.plugins.gwt.GenericVariable
import org.jenkinsci.plugins.plaincredentials.impl.StringCredentialsImpl
import hudson.security.FullControlOnceLoggedInAuthorizationStrategy
import hudson.security.HudsonPrivateSecurityRealm
import jenkins.model.Jenkins
import jenkins.model.JenkinsLocationConfiguration

// Dedicated development controller. Registration is disabled and the sole local user is an operator.
def jenkins = Jenkins.get()
def permissions = new FullControlOnceLoggedInAuthorizationStrategy()
permissions.setAllowAnonymousRead(false)
jenkins.setAuthorizationStrategy(permissions)
def realm = new HudsonPrivateSecurityRealm(false)
jenkins.setSecurityRealm(realm)
if (!realm.getAllUsers().any { it.id == 'admin' }) {
    realm.createAccount('admin', System.getenv('JENKINS_ADMIN_PASSWORD'))
}
jenkins.setNumExecutors(1)
jenkins.setSlaveAgentPort(-1)
JenkinsLocationConfiguration.get().setUrl(System.getenv('JENKINS_URL'))
jenkins.save()

// Jenkins encrypts the shared webhook token in its credential store. Keep job XML and logs clean.
def store = SystemCredentialsProvider.getInstance().getStore()
def domain = Domain.global()
def id = 'factory-gitlab-hook'
def old = store.getCredentials(domain).find { it.id == id }
def credential = new StringCredentialsImpl(CredentialsScope.GLOBAL, id, 'Factory demo push events',
        Secret.fromString(System.getenv('GITLAB_WEBHOOK_TOKEN')))
if (old == null) {
    store.addCredentials(domain, credential)
} else if (old.secret.plainText != credential.secret.plainText) {
    store.updateCredentials(domain, old, credential)
}

def job = jenkins.getItem('factory-verify') ?: jenkins.createProject(FreeStyleProject, 'factory-verify')
job.setDescription('Validate one demo ConfigMap, record evidence and open a review in Plane. Deployment is manual.')
job.setConcurrentBuild(false)
job.setBuildDiscarder(new LogRotator(30, 100, 30, 100))
def trigger = new GenericTrigger([
        new GenericVariable('EVENT', '$.object_kind'),
        new GenericVariable('GIT_REF', '$.ref'),
        new GenericVariable('REVISION', '$.after'),
        new GenericVariable('PROJECT_PATH', '$.project.path_with_namespace')], [], [])
trigger.setTokenCredentialId(id)
trigger.setRegexpFilterText('$EVENT $PROJECT_PATH $GIT_REF $REVISION')
trigger.setRegexpFilterExpression('^push root/factory-demo refs/heads/main (?!0{40}$)[0-9a-f]{40}$')
trigger.setPrintPostContent(false)
trigger.setPrintContributedVariables(false)
trigger.setShouldNotFlatten(true)
trigger.setCauseString('Factory demo push $REVISION')
job.addTrigger(trigger)
job.getBuildersList().replaceBy([new Shell('exec python3 /opt/factory/build.py')])
def archive = new ArtifactArchiver('report.json')
archive.setOnlyIfSuccessful(true)
job.getPublishersList().replaceBy([archive])
job.save()
trigger.start(job, true)
