def ranked(call):
    from discussion import render
    rows=render(call).splitlines()
    names=sorted(call['result'],key=lambda k:-call['result'][k]['net'])
    return '按净额从高到低：\n'+'\n'.join(next(line for line in rows if line.startswith(name+'：')) for name in names)
