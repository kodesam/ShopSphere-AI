const input = document.getElementById('api')
const status = document.getElementById('status')

chrome.storage.sync.get('apiBase').then(({ apiBase }) => {
  input.value = apiBase || ''
})

document.getElementById('save').addEventListener('click', async () => {
  const value = input.value.trim().replace(/\/+$/, '')
  if (value && !/^https?:\/\//i.test(value)) {
    status.style.color = '#d70015'
    status.textContent = 'Enter an http(s) address'
    return
  }
  await chrome.storage.sync.set({ apiBase: value })
  status.style.color = '#248a3d'
  status.textContent = 'Saved'
  setTimeout(() => (status.textContent = ''), 1800)
})
