import test from 'node:test';
import assert from 'node:assert/strict';
import {geometry} from '../../../src/roccia_music/studio/web/js/review-geometry.js';
const file=(ext,...body)=>new File(body,'modello.'+ext);

test('OBJ real coordinates, relative refs, colors and stable sampling with small subparts',async()=>{
  const data=file('OBJ',`# local sample
mtllib unused-sidecar.mtl
o Grande
v 10 20 30 1 0 0
v 20 20 30 1 0 0
v 10 30 30 1 0 0
f -3//1 -2//1 -1//1
g Dettaglio
v 11 20 30 0 255 0
v 11.01 20 30 0 255 0
v 11 20.01 30 0 255 0
f 4 5 6
`);
  const result=await geometry(data,500);
  assert.equal(result.count,6);
  assert.equal(result.points.length,500);
  assert.equal(result.surface,true);
  assert.deepEqual(result,await geometry(data,500));
  assert.equal(result.points.filter(p=>p.color==='#00ff00').length,1);
  for(const p of result.points){
    assert.equal(result.parts[p.part],p.color==='#ff0000'?'Grande':'Dettaglio');
    assert.ok(p.x>=10 && p.x<=20 && p.y>=20 && p.y<=30 && Math.abs(p.z-30)<1e-10);
  }
});
test('OBJ vertex-only cloud, original vertex colors and no extra points',async()=>{
  const result=await geometry(file('obj','v 1 2 3 .5 1 0\nv 2 5 1 82 31 200'));
  assert.equal(result.surface,false);
  assert.deepEqual(result.points,[{x:1,y:2,z:3,part:0,color:'#80ff00'},{x:2,y:5,z:1,part:0,color:'#521fc8'}]);
});
const asciiSTL=`solid Test
facet normal 0 0 1
outer loop
vertex 0 0 0
vertex 1 0 0
vertex 0 1 0
endloop
endfacet
endsolid Test`;
test('ASCII STL and binary VisCAM STL with a solid header',async()=>{
  const ascii=await geometry(file('stl',asciiSTL),127);
  assert.equal(ascii.parts[0],'Test');
  const bytes=Buffer.alloc(134);
  bytes.write('solid binary');bytes.writeUInt32LE(1,80);
  bytes.writeFloatLE(1,108);bytes.writeFloatLE(1,124);bytes.writeUInt16LE(0xfc00,132);
  const binary=await geometry(file('stl',bytes),127);
  for(const [i,p] of binary.points.entries()){
    assert.deepEqual(p,{...ascii.points[i],color:'#ff0000'});
    assert.ok(p.x+p.y<=1);
  }
});
const plyHeader=o=>`ply
format ${o} 1.0
element vertex 3
property float x
property float y
property float z
property uchar red
property uchar green
property uchar blue
element face 1
property list uchar int vertex_indices
end_header
`;
test('PLY same surface in ASCII, little endian and big endian',async()=>{
  const ascii=await geometry(file('ply',plyHeader('ascii'),'0 0 0 255 0 0\n1 0 0 0 255 0\n0 1 0 0 0 255\n3 0 1 2'),51);
  assert.ok(new Set(ascii.points.map(p=>p.color)).size>20);
  for(const little of [true,false]){
    const bytes=Buffer.alloc(58),view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
    view.setFloat32(15,1,little);view.setFloat32(34,1,little);
    for(const i of [12,28,44])bytes[i]=255;
    bytes[45]=3;view.setInt32(50,1,little);view.setInt32(54,2,little);
    assert.deepEqual(await geometry(file('ply',plyHeader(little?'binary_little_endian':'binary_big_endian'),bytes),51),ascii);
  }
});
test('PLY labelled point cloud, extra properties and subsampling',async()=>{
  const source=file('ply',`ply
format ascii 1.0
element vertex 4
property uchar label
property float z
property float x
property float y
property float confidence
end_header
1 1 2 3 .7
1 1 3 3 .7
2 1 4 3 .9
2 1 5 3 .9
`);
  const result=await geometry(source,2);
  assert.deepEqual(result.parts,{0:'Parte 1',1:'Parte 2'});
  assert.deepEqual(result.points.map(p=>[p.x,p.y,p.z,p.part]),[[2,3,1,0],[4,3,1,1]]);
});
test('reject incomplete, invalid, oversized and unsupported inputs',async()=>{
  for(const input of [file('txt','v 1 2 3'),file('obj','v 1 2 Infinity'),file('obj','v 0 0 0\nf 1 2 3'),file('obj','v 0'),
    file('stl',asciiSTL.split('endsolid')[0]),file('stl',new Uint8Array(84)),file('ply',plyHeader('binary_little_endian'),new Uint8Array(4)),
    file('ply',plyHeader('ascii'),'1 2 3 0 0 0'),file('ply','ply\nformat ascii 1.0\nend_header\n')]) {
    await assert.rejects(geometry(input));
  }
  await assert.rejects(geometry(file('obj','v 1 2 3'),-1));
  await assert.rejects(geometry({name:'huge.stl',size:33*1024*1024}),RangeError);
});
