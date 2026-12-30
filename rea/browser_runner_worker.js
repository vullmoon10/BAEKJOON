"use strict";
let pyodidePromise=null;

async function getRuntime(){
  if(!pyodidePromise){
    importScripts("https://cdn.jsdelivr.net/pyodide/v0.27.7/full/pyodide.js");
    pyodidePromise=loadPyodide();
  }
  return pyodidePromise;
}

self.onmessage=async event=>{
  const data=event.data||{};
  if(data.type!=="run")return;
  try{
    const py=await getRuntime();
    self.postMessage({type:"ready"});
    py.globals.set("__rea_code",String(data.code??""));
    py.globals.set("__rea_input",String(data.input??""));
    const program=[
      "import sys, io, contextlib",
      "",
      "class _ReaOutputLimit(Exception):",
      "    pass",
      "",
      "class _ReaLimitedBuffer(io.StringIO):",
      "    def write(self, value):",
      "        if self.tell() + len(value) > 1024 * 1024:",
      "            raise _ReaOutputLimit('REA_OUTPUT_LIMIT')",
      "        return super().write(value)",
      "",
      "_buffer = _ReaLimitedBuffer()",
      "_previous_stdin = sys.stdin",
      "try:",
      "    sys.stdin = io.StringIO(__rea_input)",
      "    with contextlib.redirect_stdout(_buffer):",
      "        exec(compile(__rea_code, '<REA>', 'exec'), {'__name__': '__main__'})",
      "finally:",
      "    sys.stdin = _previous_stdin",
      "_buffer.getvalue()"
    ].join("\n");
    const result=py.runPython(program);
    const output=result.toString();
    result.destroy();
    self.postMessage({type:"result",output});
  }catch(error){
    const message=String(error?.message||error);
    self.postMessage({type:"error",message,outputLimit:message.includes("REA_OUTPUT_LIMIT")});
  }
};
