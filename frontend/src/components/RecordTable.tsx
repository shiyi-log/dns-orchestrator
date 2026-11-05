import type { DNSRecord, ProviderId, RecordType } from '../types'
import { ttlLabel } from '../providerForms'
import Icon from './Icon'

interface RecordTableProps {
  records: DNSRecord[]
  domain: string
  provider?: ProviderId
  onEdit: (record: DNSRecord) => void
  onDelete: (record: DNSRecord) => void
}

export default function RecordTable({ records, domain, provider, onEdit, onDelete }: RecordTableProps) {
  return (
    <div className="table-shell">
      <table className="record-table" aria-label="DNS 解析记录">
        <thead>
          <tr>
            <th scope="col">类型</th>
            <th scope="col">主机记录</th>
            <th scope="col">记录值</th>
            <th scope="col">TTL <span className="table-unit">(秒)</span></th>
            <th scope="col">状态</th>
            <th scope="col" className="actions-heading">操作</th>
          </tr>
        </thead>
        <tbody>
          {records.map((record) => (
            <tr key={record.id}>
              <td data-label="类型"><span className={`record-type type-${record.type.toLowerCase() as Lowercase<RecordType>}`}>{record.type}</span></td>
              <td className="host" data-label="主机记录"><strong>{record.name}</strong><small>{record.name === '@' ? '根域名' : `${record.name}.${domain}`}</small></td>
              <td className="value" data-label="记录值" title={record.data}><span>{record.data}</span>{record.priority != null && <small>优先级 {record.priority}</small>}</td>
              <td className="ttl-value" data-label="TTL">{ttlLabel(record.ttl, provider)}</td>
              <td data-label="状态">
                <span className={`status status-${record.status}`}>
                  <span className="status-dot" />
                  {record.status === 'disabled' || record.provider_fields?.status === 'DISABLE' ? '已停用' : record.status === 'pending' ? '同步中' : record.status === 'error' ? '异常' : '生效中'}
                </span>
              </td>
              <td data-label="操作">
                <div className="actions">
                  <button className="icon-button" type="button" onClick={() => onEdit(record)} aria-label={`编辑 ${record.name}`} title="编辑记录"><Icon name="edit" size={16} /></button>
                  <button className="icon-button danger-hover" type="button" onClick={() => onDelete(record)} aria-label={`删除 ${record.name}`} title="删除记录"><Icon name="trash" size={16} /></button>
                </div>
              </td>
            </tr>
          ))}
          {records.length === 0 && (
            <tr><td className="empty-cell" colSpan={6}><div className="table-empty"><Icon name="search" size={26} /><strong>没有找到解析记录</strong><span>试试其他关键词或记录类型，或为当前域名新增记录。</span></div></td></tr>
          )}
        </tbody>
      </table>
    </div>
  )
}
