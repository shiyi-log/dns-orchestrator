import test from 'node:test'
import assert from 'node:assert/strict'
import { accountConnection, domainConnection } from '../src/presentation.ts'

test('an active account is connected with a success tone', () => {
  assert.deepEqual(accountConnection('active'), { label: '已连接', tone: 'success' })
})

test('an account with an error shows a connection failure', () => {
  assert.deepEqual(accountConnection('error'), { label: '连接异常', tone: 'error' })
})

test('an unverified account shows a warning instead of a healthy connection', () => {
  assert.deepEqual(accountConnection('unknown'), { label: '待验证', tone: 'warning' })
})

test('a disabled account shows a neutral disabled state', () => {
  assert.deepEqual(accountConnection('disabled'), { label: '已停用', tone: 'neutral' })
})

test('a missing account is not presented as connected', () => {
  assert.deepEqual(accountConnection(undefined), { label: '未连接', tone: 'neutral' })
})

test('an active domain has a normal connection', () => {
  assert.deepEqual(domainConnection('active'), { label: '正常', tone: 'success' })
})

test('a pending domain shows a synchronization warning', () => {
  assert.deepEqual(domainConnection('pending'), { label: '同步中', tone: 'warning' })
})

test('a domain with an error shows an error state', () => {
  assert.deepEqual(domainConnection('error'), { label: '异常', tone: 'error' })
})

test('an unsupported domain status remains unknown instead of healthy', () => {
  assert.deepEqual(domainConnection('inactive'), { label: '状态未知', tone: 'neutral' })
})

test('an empty domain status remains unknown', () => {
  assert.deepEqual(domainConnection(''), { label: '状态未知', tone: 'neutral' })
})

test('a missing domain status remains unknown', () => {
  assert.deepEqual(domainConnection(undefined), { label: '状态未知', tone: 'neutral' })
})
