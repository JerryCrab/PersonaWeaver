"""构建白名单源制品。不会读取用户数据或安装/启动依赖。"""
import argparse
import hashlib
import json
from pathlib import Path
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ['LICENSE', 'requirements.txt', '__init__.py', 'main.py', 'app.json',
          'adapters/__init__.py', 'adapters/olivos/__init__.py', 'adapters/olivos/thin.py']


def manifests(root=ROOT):
    """产品锁是 TS 资源来源；Python 资源限定类型，测试与临时文件不靠黑名单猜测。"""
    locked = json.loads((root/'agent_runtime/product-lock.json').read_text())
    agent = ['agent_runtime/'+name for name in locked['sha256']]
    agent += ['LICENSE']
    agent += ['agent_runtime/'+name for name in ('runtime-lock.json', 'product-lock.json',
              'package.json', 'scripts/setup-production.mjs')]
    core = ['__init__.py', 'pyproject.toml', 'requirements.txt', 'README.md', 'CONTRIBUTING.md', '.env.example',
            'scripts/verify_migration.py', 'adapters/__init__.py', 'infrastructure/__init__.py']
    core += [str(p.relative_to(root)) for p in (root/'docs').glob('*.md') if p.name != 'AGENTS.md']
    for folder in ('personaweaver', 'adapters/web', 'adapters/napcat', 'adapters/olivos', 'infrastructure/persistence'):
        core += [str(p.relative_to(root)) for p in (root/folder).rglob('*')
                 if p.is_file() and p.suffix in ('.py', '.sql', '.json', '.js', '.html', '.css')
                 and '__pycache__' not in p.parts]
    return {'personaweaver-core': core+agent, 'personaweaver-olivos': BRIDGE,
            'personaweaver-agent': agent}


def build(out, root=ROOT):
    version = tomllib.loads((root/'pyproject.toml').read_text())['project']['version']
    product = json.loads((root/'agent_runtime/product-lock.json').read_text())
    if product['version'] != version:
        raise ValueError('product version mismatch')
    for name, expected in product['sha256'].items():
        if hashlib.sha256((root/'agent_runtime'/name).read_bytes()).hexdigest() != expected:
            raise ValueError('product lock mismatch: '+name)
    out.mkdir(parents=True, exist_ok=True)
    for name, files in manifests(root).items():
        manifest = {}
        with zipfile.ZipFile(out/(name+'.zip'), 'w', zipfile.ZIP_DEFLATED) as archive:
            for item in sorted(set(files)):
                data = (root/item).read_bytes()
                if item == 'agent_runtime/package.json':
                    # 安装制品无测试脚本、无 P0 bundle 注册；开发 manifest 留在源码。
                    data = json.dumps({'name':'@personaweaver/agent', 'version':version,
                        'private':True, 'type':'module', 'license':'GPL-3.0-only', 'engines':{'node':'24.22.3'}}, indent=2).encode()
                archive.writestr('DeepSeekRP/'+item, data)
                manifest[item] = hashlib.sha256(data).hexdigest()
            archive.writestr('DeepSeekRP/manifest.json', json.dumps({'version':version, 'license':'GPL-3.0-only', 'schema':12,
                'bridge':1, 'context_format':5, 'persona_evolution_feature':1, 'memory_media_feature':'v402-1', 'administration_feature':'p5-prompts-history-1',
                'files':manifest}, indent=2))
        print(out/(name+'.zip'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT/'dist')
    args = parser.parse_args()
    # 显式保护运行数据，误传输出目录也不能污染它。
    if args.out.resolve().is_relative_to((ROOT/'data').resolve()):
        parser.error('artifact output must not be inside data/')
    build(args.out)


if __name__ == '__main__':
    main()
