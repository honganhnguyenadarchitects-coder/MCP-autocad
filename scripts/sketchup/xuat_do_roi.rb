# Xuat danh sach do roi tu SketchUp de danh ma (ho_so item_codes).
# Export furniture instances from SketchUp for automatic item coding.
#
# Cach dung / Usage: SketchUp > Extensions > Developer > Ruby Console, then
#   load 'D:/.../xuat_do_roi.rb'
#   XuatDoRoi.run('D:/.../do_roi.json')            # all components
#   XuatDoRoi.run('D:/.../do_roi.json', 'NOI THAT') # only on this tag (layer)
#
# Each placed component instance becomes {definition, x, y, z, size_mm, tag}. Identical
# components share a definition, so they get the same code. Groups and exploded geometry have
# no shared definition: make them components first (or they are listed under "review").
require 'json'

module XuatDoRoi
  def self.walk(entities, transform, tag_filter, out)
    entities.each do |e|
      next unless e.is_a?(Sketchup::ComponentInstance) || e.is_a?(Sketchup::Group)
      t = transform * e.transformation
      tag = e.layer ? e.layer.name : ''
      if e.is_a?(Sketchup::ComponentInstance) && (tag_filter.nil? || tag == tag_filter)
        o = t.origin
        b = e.definition.bounds
        out << { 'definition' => e.definition.name, 'x' => o.x.to_mm.round(1), 'y' => o.y.to_mm.round(1),
                 'z' => o.z.to_mm.round(1), 'tag' => tag,
                 'size_mm' => [b.width.to_mm.round, b.height.to_mm.round, b.depth.to_mm.round] }
      else
        walk(e.definition.entities, t, tag_filter, out) if e.is_a?(Sketchup::Group)
      end
    end
  end

  def self.run(path, tag_filter = nil)
    out = []
    walk(Sketchup.active_model.entities, Geom::Transformation.new, tag_filter, out)
    File.write(path, JSON.pretty_generate({ 'items' => out }))
    UI.messagebox("Da xuat #{out.size} doi tuong -> #{path}")
    out.size
  end
end
