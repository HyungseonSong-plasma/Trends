import { readFileSync } from "node:fs";
import { runTests } from "./simulator.mjs";
const schema = JSON.parse(readFileSync(new URL("../chat_message.schema.json",import.meta.url),"utf8"));
const cases = runTests(schema);
console.log(JSON.stringify({total:cases.length,passed:cases.filter(c=>c.result==="PASS").length,cases},null,2));
if(cases.some(c=>c.result!=="PASS"))process.exitCode=1;
