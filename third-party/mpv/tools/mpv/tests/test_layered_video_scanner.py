"""Compile the production JNI node scanner against focused libmpv node fixtures."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class LayeredVideoScannerTest(unittest.TestCase):
    def test_current_base_owns_hidden_enhancement_layer_metadata(self):
        compiler = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')
        if not compiler:
            self.skipTest('Host C compiler not available')
        scanner_path = ROOT / 'app/src/main/cpp/mpv_jni.c'
        if not scanner_path.is_file():
            self.skipTest('The application JNI scanner is not part of the LGPL core source bundle')
        source = scanner_path.read_text(encoding='utf-8')
        scanner = source[source.index('static const mpv_node *map_value('):
                         source.index('static void request_dolby_route(')]
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct mpv_node mpv_node;
typedef struct mpv_node_list { int num; mpv_node *values; char **keys; } mpv_node_list;
struct mpv_node { union { char *string; int flag; int64_t int64; mpv_node_list *list; } u; int format; };
enum { MPV_FORMAT_STRING=1, MPV_FORMAT_FLAG=3, MPV_FORMAT_INT64=4,
       MPV_FORMAT_NODE_ARRAY=7, MPV_FORMAT_NODE_MAP=8 };
''' + scanner + r'''
typedef struct { mpv_node node, values[12]; char *keys[12]; mpv_node_list list; } fixture;
static fixture track(char *codec, int selected, int def, int dependent, int layered) {
    fixture t={0};
    char *keys[]={"type","codec","selected","default","dependent","has-dependent-layer"};
    for(int i=0;i<6;i++)t.keys[i]=keys[i];
    t.values[0]=(mpv_node){.format=MPV_FORMAT_STRING,.u.string="video"};
    t.values[1]=(mpv_node){.format=MPV_FORMAT_STRING,.u.string=codec};
    int flags[]={selected,def,dependent,layered};
    for(int i=0;i<4;i++)t.values[i+2]=(mpv_node){.format=MPV_FORMAT_FLAG,.u.flag=flags[i]};
    return t;
}
static mpv_node node(fixture *t) {
    t->list=(mpv_node_list){.num=6,.values=t->values,.keys=t->keys};
    t->node=(mpv_node){.format=MPV_FORMAT_NODE_MAP,.u.list=&t->list};
    return t->node;
}
int main(void) {
    int layered=9;
    assert(dolby_base_track(NULL,&layered)==NULL && layered==0);
    fixture bl=track("hevc",1,0,0,1), el=track("hevc",0,0,1,0);
    mpv_node values[3]={node(&bl),node(&el)};
    mpv_node_list list={.num=1,.values=values};
    mpv_node tracks={.format=MPV_FORMAT_NODE_ARRAY,.u.list=&list};
    assert(dolby_base_track(&tracks,&layered)==&values[0] && layered==1); /* hidden EL */
    bl.values[5].u.flag=0;list.num=2;
    assert(dolby_base_track(&tracks,&layered)==&values[0] && layered==0); /* unrelated EL */
    fixture other=track("hevc",0,1,0,1);values[2]=node(&other);list.num=3;
    assert(dolby_base_track(&tracks,&layered)==&values[0] && layered==0); /* selected wins */
    bl.values[2].u.flag=0;
    assert(dolby_base_track(&tracks,&layered)==&values[2] && layered==1); /* default fallback */
    other.values[1].u.string="h264";
    assert(dolby_base_track(&tracks,&layered)==&values[2] && layered==0); /* no non-HEVC inference */
    other.values[1].u.string="hevc";other.list.num=5;
    assert(dolby_base_track(&tracks,&layered)==&values[2] && layered==0); /* old core field absent */
    assert(map_int(&values[0],"missing")==0);
    puts("current BL scanner: six ownership/selection/compatibility cases passed");
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            src=Path(directory)/'scanner.c'
            binary=Path(directory)/'scanner.exe'
            src.write_text(harness, encoding='utf-8')
            built=subprocess.run([compiler,'-std=c11','-Wall','-Wextra','-Werror',str(src),'-o',str(binary)],
                                 capture_output=True,text=True)
            self.assertEqual(0,built.returncode,built.stderr)
            result=subprocess.run([str(binary)],capture_output=True,text=True)
            self.assertEqual(0,result.returncode,result.stdout+result.stderr)
            self.assertIn('cases passed',result.stdout)


if __name__ == '__main__':
    unittest.main()
