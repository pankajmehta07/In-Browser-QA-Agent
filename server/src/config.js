import dotenv from "dotenv";
import { fileURLToPath } from "node:url";
dotenv.config({ path: fileURLToPath(new URL("../.env", import.meta.url)), quiet: true });
export const hosted = Boolean(process.env.OIDC_ISSUER);
export const defaultTeam = "local";
export const databaseUrl = process.env.DATABASE_URL || "postgresql://browserqa:browserqa_local@127.0.0.1:55432/browserqa";
