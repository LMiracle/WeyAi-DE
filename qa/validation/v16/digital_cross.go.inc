{
    cert, err := os.ReadFile(os.Getenv("CROSS_CERT")); must(err)
    roots := x509.NewCertPool(); if !roots.AppendCertsFromPEM(cert) { t.Fatal("directory cert") }
    old := http.DefaultTransport
    tr := &http.Transport{TLSClientConfig:&tls.Config{RootCAs:roots,MinVersion:tls.VersionTLS12}}
    http.DefaultTransport = tr
    defer func(){http.DefaultTransport=old; tr.CloseIdleConnections()}()
    var requests atomic.Int32
    router:=s.Handler()
    srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter,r *http.Request){
        if !strings.HasSuffix(r.URL.Path,"/actions"){router.ServeHTTP(w,r);return}
        requests.Add(1)
        rec:=httptest.NewRecorder();router.ServeHTTP(rec,r)
        t.Logf("action %d %s",rec.Code,rec.Body.String());w.WriteHeader(rec.Code);_,_=w.Write(rec.Body.Bytes())
    })); defer srv.Close()
    ca := t.TempDir()+"/kb.pem"
    must(os.WriteFile(ca,pem.EncodeToMemory(&pem.Block{Type:"CERTIFICATE",Bytes:srv.Certificate().Raw}),0600))
    emp := os.Getenv("CROSS_EMPLOYEE")
    worker := func(want string){
        t.Helper()
        out, err := osexec.CommandContext(ctx,os.Getenv("CROSS_PY"),os.Getenv("CROSS_DRIVER"),"worker",srv.URL,ca,emp,want).CombinedOutput()
        if err!=nil { t.Fatalf("worker %s: %v %s",want,err,out) }
    }
    members := func(method,key,role string,status int) string {
        t.Helper()
        url := srv.URL+"/agent/v1/libraries/"+library+"/digital-employees"
        if method=="DELETE" { url+="/"+emp }
        body:=""
        if method=="PUT" { body=fmt.Sprintf(`{"employee_id":%q,"permission":%q}`,emp,role) }
        req,err:=http.NewRequest(method,url,strings.NewReader(body));must(err)
        req.Header.Set("Authorization","Bearer "+key);req.Header.Set("Content-Type","application/json")
        res,err:=srv.Client().Do(req);must(err);defer res.Body.Close()
        out,err:=io.ReadAll(res.Body);must(err)
        if res.StatusCode!=status { t.Fatalf("%s: %d %s",method,res.StatusCode,out) };return string(out)
    }
    worker("deny")
    members("PUT",viewerKey,"viewer",403)
    members("GET",foreignKey,"",404)
    for _,role:=range []string{"viewer","editor","admin"}{
        members("PUT",ownerKey,role,200)
        got:=members("GET",ownerKey,"",200)
        if !strings.Contains(got,`"permission":"`+role+`"`) || !strings.Contains(got,`"employee_id":"`+emp+`"`){t.Fatal(got)}
        worker("allow");readCalls(retrieve)
    }
    child:=osexec.CommandContext(ctx,os.Getenv("CROSS_PY"),os.Getenv("CROSS_DRIVER"),"warm",srv.URL,ca,emp)
    var stderr bytes.Buffer
    child.Stderr=&stderr
    input,e:=child.StdinPipe();must(e)
    output,e:=child.StdoutPipe();must(e)
    must(child.Start())
    defer func(){input.Close();if e:=child.Wait();e!=nil{t.Errorf("warm worker %v: %s",e,stderr.String())}}()
    enc,dec:=json.NewEncoder(input),json.NewDecoder(output)
    sent:=0
    action := func(lib,command,want string) string {
        t.Helper()
        must(enc.Encode("知识库操作 "+lib+" "+command));sent++
        var out string;must(dec.Decode(&out))
        if !strings.HasPrefix(out,want){t.Fatalf("%s: %s",command,out)}
        if int(requests.Load())!=sent {t.Fatalf("%d messages, %d actions",sent,requests.Load())}
        return strings.TrimSpace(strings.TrimPrefix(out,want))
    }
    human:=func(role string){must(db.UpsertGrant(ctx,&store.Grant{ID:viewerGrant,LibraryID:library,ClientID:client,OrgID:org,SubjectType:"user",SubjectID:viewer,Permission:role,GrantedBy:owner}))}
    must(db.SeeMember(ctx,client,org,"102","fixture","member"))
    verify:=func(want string){
        gs,e:=db.ListGrants(ctx,library);must(e);got:=""
        for _,g:=range gs[library]{if g.SubjectType=="user" && g.SubjectID=="102"{got=g.Permission}}
        if got!=want{t.Fatalf("grant got %s want %s",got,want)}
    }
    const denied="无权操作该知识库"
    const upload="上传 guide.txt "+raw
    const give="授权 102 editor"
    action(library,upload,denied) // human viewer, employee admin
    human("admin")
    members("PUT",ownerKey,"viewer",200)
    action(library,upload,denied);action(library,give,denied);verify("");readCalls()
    members("PUT",ownerKey,"editor",200)
    action(library,give,denied);verify("")
    action(wrongLibrary,upload,denied);readCalls()
    id:=action(library,upload,"上传已受理：")
    row,e:=db.GetDocument(ctx,library,id);must(e)
    if row.Name!="guide.txt" || row.UploaderUserID!=viewer || row.Size!=int64(len(raw)){t.Fatal("upload mismatch")}
    folderID:=action(library,"建目录 工艺","已创建目录：")
    action(library,"移动 "+id+" "+folderID,"已移动")
    row,e=db.GetDocument(ctx,library,id);must(e);if row.FolderID!=folderID{t.Fatal("move")}
    members("PUT",ownerKey,"viewer",200)
    action(library,"确认删除 "+id,denied)
    action(library,"移动 "+id+" 根目录",denied)
    row,e=db.GetDocument(ctx,library,id);must(e);if row.FolderID!=folderID{t.Fatal("viewer moved document")}
    members("PUT",ownerKey,"editor",200)
    parent:=action(library,"建目录 归档","已创建目录：")
    checkParent:=func(want string){
        fs,e:=db.ListFolders(ctx,library);must(e)
        for _,f:=range fs{if f.ID==folderID && f.ParentID==want{return}}
        t.Fatal("unexpected folder parent")
    }
    action(library,"移动目录 "+folderID+" "+parent,"已移动目录");checkParent(parent)
    members("PUT",ownerKey,"viewer",200)
    action(library,"移动目录 "+folderID+" 根目录",denied);checkParent(parent)
    members("PUT",ownerKey,"editor",200)
    action(library,"移动目录 "+folderID+" 根目录","已移动目录");checkParent("")
    action(library,"移动 "+id+" 根目录","已移动")
    row,e=db.GetDocument(ctx,library,id);must(e);if row.FolderID!=""{t.Fatal("not root")}
    checkName:=func(want string){
        l,e:=db.GetLibrary(ctx,client,org,library);must(e)
        if l.Name!=want||l.OwnerUserID!=owner{t.Fatal("library metadata mismatch")}
    }
    action(library,"库改名 工艺文档",denied);checkName("search-dataset")
    members("PUT",ownerKey,"admin",200)
    human("editor");action(library,"库改名 工艺文档",denied);checkName("search-dataset")
    human("admin");action(library,"库改名 工艺文档","已修改库名");checkName("工艺文档")
    action(library,"授权 "+viewer+" admin",denied);action(library,"确认撤权 "+owner,denied)
    members("PUT",ownerKey,"editor",200)
    action(library,"库改名 禁止",denied);checkName("工艺文档")
    t.Log("PASS folder reparent, document root, admin rename, demotion, owner and self protection")
    row,e=db.GetDocument(ctx,library,id);must(e);if row.Status!=store.DocActive{t.Fatal("viewer deleted")}
    members("PUT",ownerKey,"editor",200)
    action(library,"确认删除 "+id,"已删除")
    var status string;must(db.DB.QueryRowContext(ctx,"SELECT status FROM kb_documents WHERE id=?",id).Scan(&status));if status!=store.DocDeleted{t.Fatal(status)}
    mu.Lock();t.Log("file calls",events);events=nil;mu.Unlock()
    members("PUT",ownerKey,"admin",200)
    human("editor");action(library,give,denied);verify("");human("admin")
    action(library,give,"已授权");verify("editor")
    action(library,"授权 102 viewer","已授权");verify("viewer")
    action(library,"确认撤权 102","已撤权");verify("")
    grant()
    t.Log("PASS upload, folder, move, delete, grant, downgrade, revoke, dual role denial")
    members("DELETE",ownerKey,"",200)
    if !strings.Contains(members("GET",ownerKey,"",200),`"grants":[]`){t.Fatal("not removed")}
    human("admin");action(library,give,denied);verify("");grant()
    worker("deny");readCalls()
    t.Logf("PASS warm NativeDirect pid=%d messages=%d actions=%d",child.Process.Pid,sent,requests.Load())
    t.Log("PASS DE directory + KB SQL roles + worker hit + revoke + tenant and viewer denial")
}