import { validateSteps } from "./actionSchema.js";
import { parseFindingInstruction } from "./findingInstructions.js";

export function parseInstruction(instruction) {
  const lines = instruction
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);

  return validateSteps(lines.flatMap(line => {
    const navigation = line.replace(/\.$/, "").match(/^(?:go\s*to|navigate to) (.+?) on (https?:\/\/\S+)$/i);
    return navigation ? [{ action: "goto", target: navigation[2] }, { action: "goto", target: navigation[1] }] : [parseLine(line)];
  }));
}

function parseLine(line) {
  const cleanLine = line.replace(/\.$/, "");
  if (/(?:[,;.!?]\s*|\b(?:and|then)\s+)(?:then\s+)?(?:go to|open|navigate|visit|type|enter|fill|click|press|select|check|verify|create|add|submit|log\s*in|sign\s*in)\b/i.test(cleanLine)) {
    throw new Error(`Unsupported instruction line: "${line}"`);
  }
  const navigate = cleanLine.match(/^open url (https?:\/\/\S+)$/i);
  if (navigate) return { action: "navigate", target: navigate[1] };
  const urlCheck = cleanLine.match(/^check that url contains (.+)$/i);
  if (urlCheck) return { action: "check_url", value: urlCheck[1] };

  const findingInstruction = parseFindingInstruction(cleanLine);
  if (findingInstruction) return findingInstruction;

  const findingMatch = cleanLine.match(/^check that finding (\S+) on (\S+) is resolved$/i);
  if (findingMatch) {
    return { action: "check_finding", rule: findingMatch[1], location: findingMatch[2] };
  }

  const goToMatch = cleanLine.match(/^(?:go\s*to|navigate to) (.+)$/i);
  if (goToMatch) {
    return {
      action: "goto",
      target: goToMatch[1]
    };
  }

  const typeMatch = cleanLine.match(/^type (.+) into (.+)$/i);
  if (typeMatch) {
    return {
      action: "type",
      value: typeMatch[1],
      target: typeMatch[2]
    };
  }

  const clearMatch = cleanLine.match(/^clear (.+)$/i);
  if (clearMatch) {
    return { action: "clear", target: clearMatch[1] };
  }

  const doubleClickMatch = cleanLine.match(/^double click (.+)$/i);
  if (doubleClickMatch) {
    return { action: "double_click", target: doubleClickMatch[1] };
  }

  const selectMatch = cleanLine.match(/^select (.+) from (.+)$/i);
  if (selectMatch) {
    return {
      action: "select",
      value: selectMatch[1],
      target: selectMatch[2],
    };
  }

  const uncheckMatch = cleanLine.match(/^uncheck (.+)$/i);
  if (uncheckMatch) {
    return { action: "uncheck", target: uncheckMatch[1] };
  }

  const checkControlMatch = cleanLine.match(/^check (?!that\b)(.+)$/i);
  if (checkControlMatch) {
    if (/[:]|\b(?:flow|using|with|named|works|working|succeeds)\b/i.test(checkControlMatch[1])) {
      throw new Error(`Unsupported instruction line: "${line}"`);
    }
    return { action: "check", target: checkControlMatch[1] };
  }

  const pressMatch = cleanLine.match(/^press (.+) in (.+)$/i);
  if (pressMatch) {
    return {
      action: "press",
      value: pressMatch[1],
      target: pressMatch[2],
    };
  }

  if (/^press escape$/i.test(cleanLine)) {
    return { action: "press_escape" };
  }

  const hoverMatch = cleanLine.match(/^hover over (.+)$/i);
  if (hoverMatch) {
    return { action: "hover", target: hoverMatch[1] };
  }

  const waitMatch = cleanLine.match(/^wait for (.+)$/i);
  if (waitMatch) {
    return { action: "wait_for", target: waitMatch[1] };
  }

  const clickMatch = cleanLine.match(/^click (?:on )?(.+)$/i);
  if (clickMatch) {
    return {
      action: "click",
      target: clickMatch[1]
    };
  }

  const visibleMatch = cleanLine.match(/^check that (.+) is visible$/i);
  if (visibleMatch) {
    return {
      action: "check_visible",
      target: visibleMatch[1]
    };
  }

  const hiddenMatch = cleanLine.match(/^check that (.+) is hidden$/i);
  if (hiddenMatch) {
    return { action: "check_hidden", target: hiddenMatch[1] };
  }

  const enabledMatch = cleanLine.match(/^check that (.+) is enabled$/i);
  if (enabledMatch) {
    return { action: "check_enabled", target: enabledMatch[1] };
  }

  const disabledMatch = cleanLine.match(/^check that (.+) is disabled$/i);
  if (disabledMatch) {
    return { action: "check_disabled", target: disabledMatch[1] };
  }

  const uncheckedMatch = cleanLine.match(/^check that (.+) is unchecked$/i);
  if (uncheckedMatch) {
    return { action: "check_unchecked", target: uncheckedMatch[1] };
  }

  const checkedMatch = cleanLine.match(/^check that (.+) is checked$/i);
  if (checkedMatch) {
    return { action: "check_checked", target: checkedMatch[1] };
  }

  const textMatch = cleanLine.match(/^check that (.+) has text (.+)$/i);
  if (textMatch) {
    return {
      action: "check_text",
      target: textMatch[1],
      value: textMatch[2],
    };
  }

  const valueMatch = cleanLine.match(/^check that (.+) equals (.+)$/i);
  if (valueMatch) {
    return {
      action: "check_value",
      target: valueMatch[1],
      value: valueMatch[2],
    };
  }

  const pageTitleMatch = cleanLine.match(/^check that page title contains (.+)$/i);
  if (pageTitleMatch) {
    return { action: "check_page_title", value: pageTitleMatch[1] };
  }

  const containsMatch = cleanLine.match(/^check that (.+) contains (.+)$/i);
  if (containsMatch) {
    return {
      action: "check_contains",
      target: containsMatch[1],
      value: containsMatch[2]
    };
  }

  throw new Error(`Unsupported instruction line: "${line}"`);
}
