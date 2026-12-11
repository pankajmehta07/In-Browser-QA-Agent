import crypto from "node:crypto";
import fs from "node:fs/promises";
import { hosted } from "./config.js";
import { getRecord, putRecord, teamId } from "./database.js";

let keyPromise;
async function encryptionKey() {
  if (process.env.ENCRYPTION_KEY) return process.env.ENCRYPTION_KEY;
  if (hosted) throw new Error("ENCRYPTION_KEY is required for hosted storage.");
  keyPromise ||= (async () => {
    const file = new URL("../data/encryption.key", import.meta.url);
    await fs.mkdir(new URL("../data/", import.meta.url), { recursive: true });
    try { await fs.writeFile(file, crypto.randomBytes(32).toString("base64"), { flag: "wx", mode: 0o600 }); }
    catch (error) { if (error.code !== "EEXIST") throw error; }
    return (await fs.readFile(file, "utf8")).trim();
  })();
  return keyPromise;
}
export function seal(value, scope, encodedKey) {
  const key = Buffer.from(encodedKey, "base64");
  if (key.length !== 32) throw new Error("ENCRYPTION_KEY must be 32 random bytes encoded as base64.");
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, iv);
  cipher.setAAD(Buffer.from(scope));
  const data = Buffer.concat([cipher.update(JSON.stringify(value), "utf8"), cipher.final()]);
  return { version: 1, iv: iv.toString("base64"), tag: cipher.getAuthTag().toString("base64"), data: data.toString("base64") };
}
export function unseal(value, scope, encodedKey) {
  const decipher = crypto.createDecipheriv("aes-256-gcm", Buffer.from(encodedKey, "base64"), Buffer.from(value.iv, "base64"));
  decipher.setAAD(Buffer.from(scope));
  decipher.setAuthTag(Buffer.from(value.tag, "base64"));
  return JSON.parse(Buffer.concat([decipher.update(Buffer.from(value.data, "base64")), decipher.final()]).toString("utf8"));
}
export async function storeSecret(id, value, client) {
  await putRecord("secret", id, seal(value, `${teamId()}:${id}`, await encryptionKey()), client);
}
export async function readSecret(id) {
  const record = await getRecord("secret", id);
  return record ? unseal(record, `${teamId()}:${id}`, await encryptionKey()) : null;
}
