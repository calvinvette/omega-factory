import Keycloak from './keycloak.js'

const ui = id => document.getElementById(id)
const notice = message => { ui('notice').textContent = message }
const show = (id, visible) => { ui(id).hidden = !visible }
const redirectUri = location.origin + '/'
const labels = ['Source branch', 'Verification job', 'Evidence artifact', 'Tracking run', 'Review item', 'Deployment']
let config, auth, user, snapshot, queued, timer, refreshing = false

function element(tag, text, type) {
  const node = document.createElement(tag)
  node.textContent = text
  if (type) node.className = type
  return node
}

function signedOut(message = '') {
  clearTimeout(timer)
  user = snapshot = queued = null
  ui('profile').close()
  for (const id of ['name', 'username', 'subject', 'role', 'revision', 'checks']) ui(id).replaceChildren()
  show('account', false)
  show('workspace', false)
  show('welcome', true)
  show('signin', Boolean(auth))
  show('retry', !auth)
  notice(message)
}

async function api(path, body) {
  const subject = auth.subject
  try { await auth.updateToken(30) } catch { throw new Error('401') }
  if (!auth.token || !subject || auth.subject !== subject) throw new Error('401')
  const options = { headers: { Authorization: `Bearer ${auth.token}` }, credentials: 'omit', redirect: 'error',
    cache: 'no-store', signal: AbortSignal.timeout(22000) }
  if (body) {
    options.method = 'POST'
    options.headers['Content-Type'] = 'application/json'
    options.body = JSON.stringify(body)
  }
  const res = await fetch('/api/' + path, options)
  if (!res.ok) throw new Error(String(res.status))
  return res.json()
}

function render(data) {
  snapshot = data
  const passed = data.checks.filter(row => row.ok).length
  const complete = passed === labels.length && passed === data.checks.length &&
    data.checks.some(row => row.name === 'Jenkins' && row.ok)
  ui('summary').textContent = data.running ? 'Verification in progress' : complete ? 'Ready for review' : 'Review required'
  ui('revision').textContent = data.revision ? `main · ${data.revision}` : 'main · unavailable'
  ui('checked').textContent = 'Checked ' + new Date(data.checkedAt * 1000).toLocaleTimeString()
  ui('count').textContent = `${passed} of ${data.checks.length} verified`
  ui('checks').replaceChildren(...data.checks.map((row, index) => {
    const item = element('li', '', row.ok ? 'ok' : 'wait')
    const link = element('a', row.name + ' ↗')
    link.href = config.tools[index]
    link.target = '_blank'
    link.rel = 'noopener noreferrer'
    const status = row.ok ? (row.name === 'Argo CD' ? 'Manual' : 'Verified') : 'Pending'
    item.append(element('span', row.ok ? '✓' : '•', 'marker'), link, element('span', labels[index], 'description'),
      element('span', row.detail, 'detail'), element('span', status, 'status'))
    return item
  }))
  if (queued && data.revision && data.revision !== queued.revision) {
    queued = null
    notice('Branch main changed during verification. Review the new commit before retrying.')
  } else if (queued && data.revision === queued.revision && data.build > queued.previous && !data.running) {
    queued = null
    notice(complete ? 'Verification completed. No deployment was started.' : 'The new build needs review.')
  } else if (queued && Date.now() - queued.start > 120000) {
    queued = null
    notice('Jenkins has not reported a completed build yet. Refresh to check again.')
  }
  ui('verify').disabled = !data.revision || !Number.isInteger(data.build) || data.running || Boolean(queued)
  show('workspace', true)
}

async function refresh() {
  if (refreshing || !auth.authenticated) return
  refreshing = true
  ui('refresh').disabled = true
  clearTimeout(timer)
  try {
    const account = await api('me')
    if (account.subject !== auth.subject) throw new Error('401')
    user = account
    const operator = user.permissions.includes('verify')
    ui('username').textContent = ui('name').textContent = user.username
    ui('subject').textContent = user.subject
    ui('avatar').textContent = user.username.slice(0, 1).toUpperCase()
    ui('permission').textContent = operator ? 'Operator' : 'Viewer'
    ui('role').textContent = operator ? 'Factory operator · Read evidence and request verification' :
      user.role ? 'Factory viewer · Read evidence' : 'No Factory role assigned'
    show('account', true)
    show('verify', operator)
    show('welcome', false)
    if (!user.permissions.includes('read')) {
      show('workspace', false)
      ui('checks').replaceChildren()
      notice('Your account has no Factory role. Open your account to copy the user ID for your administrator.')
      return
    }
    const result = await api('evidence')
    if (!queued && ui('notice').dataset.kind !== 'action') notice('')
    render(result)
  } catch (err) {
    if (err.message === '401' || err.message === '403') {
      auth.clearToken()
      signedOut('Your access changed. Sign in again to continue.')
    } else {
      show('workspace', false)
      notice('Unable to verify your session or reach Factory. Retrying shortly.')
    }
  } finally {
    refreshing = false
    ui('refresh').disabled = false
    if (auth.authenticated) timer = setTimeout(refresh, queued || snapshot?.running ? 5000 : 20000)
  }
}

ui('verify').onclick = async () => {
  if (!snapshot?.revision || !Number.isInteger(snapshot.build) || snapshot.running || queued) return
  ui('verify').disabled = true
  const { revision, build: previous } = snapshot
  ui('notice').dataset.kind = 'action'
  try {
    const result = await api('verify', { revision })
    if (result.queued !== revision) throw new Error('409')
    queued = { previous, revision: result.queued, start: Date.now() }
    notice('Verification requested. Waiting for Jenkins to report the result.')
  } catch (err) {
    notice(({ '409': 'The main branch changed. Review the new revision before retrying.',
      '429': 'A verification was requested recently. Please wait 30 seconds.' })[err.message]
      || 'Could not request verification. Check your access and try again.')
  }
  await refresh()
}
ui('refresh').onclick = () => { delete ui('notice').dataset.kind; refresh() }
ui('account').onclick = () => ui('profile').showModal()
ui('retry').onclick = () => location.reload()
ui('logout').onclick = () => auth.logout({ redirectUri, logoutMethod: 'POST' })
ui('signin').onclick = () => auth.login({ redirectUri })
window.addEventListener('pageshow', e => { if (e.persisted) location.reload() })
window.addEventListener('pagehide', () => { signedOut(); auth?.clearToken() })
document.addEventListener('visibilitychange', () => { if (!document.hidden && auth?.authenticated) refresh() })

try {
  config = await (await fetch('/api/config', { credentials: 'omit', redirect: 'error' })).json()
  const issuer = new URL(config.issuer)
  if (location.origin !== config.origin || issuer.origin !== 'https://' + location.hostname + ':8443'
      || issuer.pathname !== '/realms/omega' || config.clientId !== 'omega-factory-ui') throw new Error()
  ui('hostui').href = config.hostui
  show('hostui', true)
  ui('security').href = config.issuer + '/account/'
  ui('linked').href = config.issuer + '/account/account-security/linked-accounts'
  auth = new Keycloak({ url: issuer.origin, realm: 'omega', clientId: config.clientId })
  const active = await auth.init({ onLoad: 'check-sso', pkceMethod: 'S256', responseMode: 'fragment',
    redirectUri, checkLoginIframe: false, logoutMethod: 'POST' })
  if (active) await refresh()
  else signedOut()
} catch {
  auth = null
  signedOut('Could not connect to Omega Identity. Check your connection and try again.')
}
