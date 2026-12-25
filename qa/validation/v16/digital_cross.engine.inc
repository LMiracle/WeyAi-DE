        case "GET "+dataset+"/documents":
            reply(map[string]any{"docs":[]map[string]any{{"id":r.URL.Query().Get("id"),"dataset_id":"search-dataset","parser_id":"naive","pipeline_id":"","pipeline_version_id":"","parser_config":map[string]any{}}}})
        case "GET "+dataset+"/artifacts/alteration":
            reply(map[string]any{"eligible_doc_ids":[]string{},"involved_doc_ids":[]string{}})
        case "POST "+dataset+"/chunks", "PATCH "+dataset+"/documents/original-3", "DELETE "+dataset+"/documents":
            reply(true)
