import React from "react";

const lines = value => value.split("\n").map(item => item.trim()).filter(Boolean);

export function v3Options(url, limits, value) {
  return { ...limits, autoRun: value.autoRun, authorization: {
    version: 1, profile: value.profile, navigationOrigins: [...new Set([new URL(url).origin, ...lines(value.navigation)])],
    apiOrigins: lines(value.api), readPostEndpoints: lines(value.readPosts), disposableRecordsOnly: true,
  } };
}

export function V3Authorization({ value, onChange }) {
  function change(key, next) { onChange({ ...value, [key]: next }); }
  return <div className="av3-authorization">
    <label>Testing authorization<select aria-label="Testing authorization" value={value.profile} onChange={e => change("profile", e.target.value)}><option value="browse">Browsing and search</option><option value="workflow">Authorized workflow testing</option></select></label>
    <label className="pa-check"><input type="checkbox" checked={value.autoRun} onChange={e => change("autoRun", e.target.checked)} />Run validated cases automatically within this scope</label>
    <details><summary>Website dependencies</summary>
      <label>Additional navigation origins<textarea rows={2} value={value.navigation} onChange={e => change("navigation", e.target.value)} placeholder="https://help.example.com" /></label>
      <label>API origins<textarea rows={2} value={value.api} onChange={e => change("api", e.target.value)} placeholder="https://api.example.com" /></label>
      <label>Approved read-only POST endpoints<textarea rows={2} value={value.readPosts} onChange={e => change("readPosts", e.target.value)} placeholder="https://api.example.com/search" /></label>
    </details>
  </div>;
}
