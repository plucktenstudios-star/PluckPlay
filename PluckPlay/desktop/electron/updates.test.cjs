const assert = require('node:assert/strict')
const test = require('node:test')
const { selectUpdate } = require('./updates.cjs')

const base = 'https://github.com/plucktenstudios-star/PluckPlay/releases/download/'
function release(version, names, draft = false) {
  return { tag_name: version, draft, assets: names.map(name => ({ name, state: 'uploaded',
    browser_download_url: `${base}${version}/${name}` })) }
}

test('one preview release can carry Android, ordinary Windows and public Windows builds', () => {
  const v = '2.0.0-preview.7'
  const windows = `PluckPlay-${v}-Windows-x64.zip`
  const publicWindows = `PluckPlay-${v}-Publico-Windows-x64.zip`
  const releases = [release(`v${v}`, ['PluckPlay-Android-Preview-7.apk', windows, publicWindows]),
    release('v2.0.0-preview.6', ['PluckPlay-2.0.0-preview.6-Windows-x64.zip'])]
  assert.deepEqual(selectUpdate(releases, '2.0.0-preview.5', false), { version: v, url: `${base}v${v}/${windows}` })
  assert.deepEqual(selectUpdate(releases, '2.0.0-preview.5', true), { version: v, url: `${base}v${v}/${publicWindows}` })
  assert.equal(selectUpdate(releases, v, false), null)
})

test('ignores drafts and mismatched download URLs, and orders preview numbers numerically', () => {
  const bad = release('v2.0.0-preview.12', ['PluckPlay-2.0.0-preview.12-Windows-x64.zip'])
  bad.assets[0].browser_download_url = 'https://other.example/update.zip'
  const releases = [release('v2.0.0-preview.13', ['PluckPlay-2.0.0-preview.13-Windows-x64.zip'], true), bad,
    release('v2.0.0-preview.9', ['PluckPlay-2.0.0-preview.9-Windows-x64.zip']),
    release('v2.0.0-preview.10', ['PluckPlay-2.0.0-preview.10-Windows-x64.zip'])]
  assert.equal(selectUpdate(releases, '2.0.0-preview.7', false).version, '2.0.0-preview.10')
})

test('prefers Setup.exe over zip for newer releases and ignores already-installed Setup.exe', () => {
  const releases = [release('v2.0.21', ['PluckPlay-2.0.21-Windows-x64.zip', 'PluckPlay-2.0.21-Windows-x64-Setup.exe'])]
  assert.equal(selectUpdate(releases, '2.0.20', false).url, `${base}v2.0.21/PluckPlay-2.0.21-Windows-x64-Setup.exe`)
  assert.equal(selectUpdate(releases, '2.0.21', false), null)
})
