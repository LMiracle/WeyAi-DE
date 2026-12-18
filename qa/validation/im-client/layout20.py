from pathlib import Path

def inspect_layout(page,root,log):
    folder=Path(root)/'dist/im20-layout-check';folder.mkdir(exist_ok=True)
    for width,height in ((1280,800),(390,812),(320,650)):
        page.set_viewport_size(dict(width=width,height=height))
        page.wait_for_timeout(500)
        nav=page.get_by_role('navigation',name='主导航')
        for name in ('知识库','我的','通讯录'):
            nav.get_by_role('button',name=name,exact=True).click()
            page.get_by_role('heading',name=name,exact=True).wait_for()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.get_by_text('查看会话',exact=True).first.click()
        box=page.locator('.rich-input[contenteditable=true]').first;box.wait_for();page.wait_for_timeout(350)
        dims=page.evaluate("""()=>{const rect=s=>{const r=document.querySelector(s)?.getBoundingClientRect();return r?[r.x,r.y,r.right,r.bottom].map(Math.round):null};return {nav:rect('nav'),chat:rect('main'),editor:rect('.rich-input'),aside:rect('aside'),width:document.documentElement.scrollWidth}}""")
        log('layout',width,dims)
        page.screenshot(path=str(folder/f'chat-{width}.png'))
        assert dims['width']<=width and dims['editor'][3]<=height and dims['editor'][2]<=width
        assert dims['nav'][2]<=dims['chat'][0] and bool(dims['aside'])==(width>=768)
        assert page.locator('main header').get_by_text('数字员工',exact=True).count()==1
        if width<768:
            page.get_by_role('button',name='返回会话列表').click()
            page.locator('aside input').first.wait_for()
        page.get_by_role('button',name='定位消息搜索').click()
        from playwright.sync_api import expect
        expect(page.locator('aside input').first).to_be_focused()
    log('PASS layout: wide/narrow, navigation, composer and search focus')
