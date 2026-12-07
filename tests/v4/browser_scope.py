"""浏览器回归共享的配置目录选择，不再通过手填身份绕过总览。"""
import json

def select_scope(page,prefix,bot,kind,ident):
 page.get_by_label(prefix+'机器人',exact=True).select_option(bot)
 page.get_by_label(prefix+'作用域',exact=True).select_option(json.dumps(['qq',bot,kind,ident],separators=(',',':')))
