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
